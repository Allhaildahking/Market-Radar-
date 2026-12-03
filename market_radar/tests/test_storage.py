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
