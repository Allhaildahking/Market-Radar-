from market_radar.storage import Store

def test_store_persists_and_deduplicates_events(tmp_path):
    store = Store(str(tmp_path / "radar.sqlite3"))
    item = {
        "id": "evt-1", "source": "test", "title": "Bitcoin update",
        "link": "https://example.com/post", "published": None,
        "detected": "2026-12-03T00:00:00+00:00", "level": "HIGH",
        "summary": "test", "assets": ["CRYPTO"],
    }
    store.save_item(item)
    store.save_item(item)
    assert store.has_seen("evt-1")
    assert store.latest_items(5)[0]["title"] == "Bitcoin update"
    store.close()


def test_calendar_events_persist_separately_and_survive_store_reopen(tmp_path):
    database = str(tmp_path / "radar.sqlite3")
    store = Store(database)
    event = {
        "id": "calendar-1",
        "title": "US CPI",
        "starts_at": "2027-01-13T13:30:00+00:00",
        "source": "BLS",
    }
    store.save_calendar_event(event)
    store.save_calendar_event({**event, "title": "US CPI Release"})
    store.close()

    reopened = Store(database)
    saved = reopened.latest_calendar_events()
    assert saved == [{**event, "title": "US CPI Release"}]
    reopened.delete_calendar_event("calendar-1")
    assert reopened.latest_calendar_events() == []
    reopened.close()


def test_single_writer_queue_deduplicates_rss_and_websocket_concurrently(tmp_path):
    import asyncio
    from datetime import datetime, timezone
    from market_radar.events import market_event

    async def scenario():
        store = Store(str(tmp_path / "single-writer.sqlite3"))
        await store.start_writer()
        detected = datetime.now(timezone.utc)
        ws = market_event("wire", "ws", "Fed announces emergency rate decision",
                          "https://example.com/fed?utm_source=ws", detected_at=detected).to_item()
        rss = market_event("publisher", "rss", "Fed announces emergency rate decision",
                           "http://example.com/fed/", detected_at=detected).to_item()
        results = await asyncio.gather(
            store.write("save_item", ws),
            store.write("save_item", rss),
        )
        assert sorted(results) == [False, True]
        assert len(store.latest_items(10)) == 1
        await store.stop_writer()
        store.close()

    asyncio.run(scenario())


def test_sqlite_writer_uses_wal_and_normal_synchronous_mode(tmp_path):
    store = Store(str(tmp_path / "wal.sqlite3"))
    assert store.db.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
    assert store.db.execute("PRAGMA synchronous").fetchone()[0] == 1
    store.close()



def test_typed_stream_snapshot_is_not_displaced_by_other_event_types(tmp_path):
    store = Store(str(tmp_path / "typed-stream.sqlite3"))
    store.save_stream_event("ticker", {"symbol": "BTCUSDT", "price": 100000})
    store.save_stream_event("liquidation_summary", {"total_usd": 1234})
    store.save_stream_event("ticker", {"symbol": "ETHUSDT", "price": 3000})
    store.save_stream_event("liquidation", {"id": "liq-1"})

    summaries = store.latest_stream_events_by_type(["liquidation_summary"], 1)
    tickers = store.latest_stream_events_by_type(["ticker"], 10)

    assert summaries[0]["data"]["total_usd"] == 1234
    assert [row["data"]["symbol"] for row in tickers] == ["BTCUSDT", "ETHUSDT"]
    assert store.latest_stream_events_by_type([], 10) == []
    store.close()


def test_corrupt_stream_payload_does_not_break_history_reads(tmp_path):
    store = Store(str(tmp_path / "corrupt-stream.sqlite3"))
    valid_id = store.save_stream_event("ticker", {"symbol": "BTCUSDT"})
    with store._lock:
        store.db.execute(
            "INSERT INTO stream_events (event_type, payload, created_at) VALUES (?, ?, ?)",
            ("ticker", "{not-json", "2026-12-06T00:00:00+00:00"),
        )
        store.db.commit()

    assert [row["id"] for row in store.latest_stream_events(10)] == [valid_id]
    assert [row["id"] for row in store.stream_events_after(0, 10)] == [valid_id]
    store.close()



def test_stream_retention_deletes_only_events_older_than_seven_days(tmp_path):
    store = Store(str(tmp_path / "retention.sqlite3"))
    store.save_stream_event("ticker", {"symbol": "OLD"})
    with store._lock:
        store.db.execute(
            "UPDATE stream_events SET created_at = ? WHERE event_id = 1",
            ("2026-12-01T00:00:00+00:00",),
        )
        store.db.commit()
    store.save_stream_event("ticker", {"symbol": "FRESH"})
    store.save_item({
        "id": "keep-news", "source": "test", "title": "Keep this story",
        "link": "https://example.com/news", "detected": "2026-12-01T00:00:00+00:00",
        "level": "LOW",
    })
    store.save_calendar_event({
        "id": "keep-calendar", "title": "Keep this event",
        "starts_at": "2026-12-01T00:00:00+00:00",
    })

    assert store.cleanup_stream_events(7) == 1
    assert [row["data"]["symbol"] for row in store.latest_stream_events(10)] == ["FRESH"]
    assert store.has_seen("keep-news")
    assert len(store.latest_calendar_events()) == 1
    store.close()
