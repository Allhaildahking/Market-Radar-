import asyncio
import os
import pytest

from market_radar.postgres_storage import PostgresStore


@pytest.fixture
def store():
    url = os.getenv("DATABASE_URL")
    if not url:
        pytest.skip("DATABASE_URL is not configured")
    db = PostgresStore(url)
    db._execute("TRUNCATE stream_events, calendar_events, source_state, seen RESTART IDENTITY")
    yield db
    db.close()


def test_postgres_news_deduplication_and_reopen(store):
    item = {
        "id": "pg-news-1", "source": "test", "title": "Bitcoin market update",
        "link": "https://example.com/bitcoin", "published": None,
        "detected": "2026-12-06T00:00:00+00:00", "level": "HIGH",
        "summary": "Persisted test item",
    }
    assert store.save_item(item) is True
    assert store.save_item(item) is False
    assert store.has_seen("pg-news-1")
    assert store.latest_items(10)[0]["title"] == item["title"]


def test_postgres_calendar_upsert_and_delete(store):
    event = {"id": "pg-calendar-1", "title": "US CPI",
             "starts_at": "2027-01-13T13:30:00+00:00"}
    store.save_calendar_event(event)
    store.save_calendar_event({**event, "title": "US CPI revised"})
    assert store.latest_calendar_events(10) == [{**event, "title": "US CPI revised"}]
    store.delete_calendar_event(event["id"])
    assert store.latest_calendar_events(10) == []


def test_postgres_stream_cursor_replay_and_typed_reads(store):
    first = store.save_stream_event("ticker", {"symbol": "BTCUSDT"})
    store.save_stream_event("liquidation_summary", {"total_usd": 1234})
    last = store.save_stream_event("liquidation", {"id": "liq-1"})
    snapshot = store.stream_replay_snapshot(first, 10)
    assert snapshot["latest"] == last
    assert [event["event"] for event in snapshot["events"]] == [
        "liquidation_summary", "liquidation"
    ]
    assert store.latest_stream_events_by_type(["liquidation_summary"], 1)[0]["data"]["total_usd"] == 1234
    assert store.stream_events_after(first, 10)[-1]["id"] == last


def test_postgres_single_writer_serializes_concurrent_deduplication(store):
    async def scenario():
        await store.start_writer()
        item = {"id": "pg-race", "source": "test", "title": "Fed decision",
                "link": "https://example.com/fed",
                "detected": "2026-12-06T00:00:00+00:00", "level": "HIGH"}
        results = await asyncio.gather(
            store.write("save_item", item),
            store.write("save_item", item),
        )
        assert sorted(results) == [False, True]
        await store.stop_writer()
    asyncio.run(scenario())
