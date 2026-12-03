from market_radar.cross_source import find_related
from market_radar.storage import Store

def _item(item_id, source, title, url):
    return {"id": item_id, "source": source, "title": title, "link": url,
            "source_url": url, "detected": "2026-12-03T00:00:00+00:00",
            "level": "HIGH", "summary": "", "assets": []}

def test_cross_source_match_finds_other_publisher_without_claiming_truth(tmp_path):
    store = Store(str(tmp_path / "cross.sqlite3"))
    original = _item("1", "X @official", "Central bank announces emergency interest rate decision", "https://x.com/official/status/1")
    store.save_item(original)
    incoming = _item("2", "GDELT", "Central bank announces emergency interest rate decision today", "https://news.example/story")
    matches = find_related(incoming, store)
    assert len(matches) == 1
    assert matches[0]["source"] == "X @official"
    store.close()
