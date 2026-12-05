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
