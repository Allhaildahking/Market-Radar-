from market_radar.cross_source import find_related
from market_radar.storage import Store

def _item(item_id, source, title, url):
    return {"id": item_id, "source": source, "title": title, "link": url,
            "source_url": url, "published": "2026-12-03T00:00:00+00:00",
            "detected": "2026-12-03T00:00:00+00:00",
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


def test_cross_source_match_rejects_stale_headline_even_when_titles_match(tmp_path):
    store = Store(str(tmp_path / "stale.sqlite3"))
    old = _item("old", "Old publisher", "Central bank announces emergency interest rate decision",
                "https://old.example/story")
    old["published"] = "2026-11-01T00:00:00+00:00"
    store.save_item(old)
    incoming = _item("new", "Current publisher",
                     "Central bank announces emergency interest rate decision today",
                     "https://new.example/story")
    incoming["published"] = "2026-12-03T00:00:00+00:00"
    assert find_related(incoming, store) == []
    store.close()


def test_cross_source_match_uses_publication_time_within_window(tmp_path):
    store = Store(str(tmp_path / "fresh.sqlite3"))
    old = _item("prior", "Publisher A", "Central bank announces emergency interest rate decision",
                "https://a.example/story")
    old["published"] = "2026-12-03T10:00:00+00:00"
    store.save_item(old)
    incoming = _item("current", "Publisher B",
                     "Central bank announces emergency interest rate decision today",
                     "https://b.example/story")
    incoming["published"] = "2026-12-03T11:00:00+00:00"
    assert len(find_related(incoming, store)) == 1
    store.close()



def test_cross_source_match_does_not_use_ingestion_time_when_publisher_time_is_missing(tmp_path):
    store = Store(str(tmp_path / "undated.sqlite3"))
    original = _item("1", "Publisher A",
                     "Central bank announces emergency interest rate decision",
                     "https://a.example/story")
    original.pop("published")
    store.save_item(original)

    incoming = _item("2", "Publisher B",
                     "Central bank announces emergency interest rate decision today",
                     "https://b.example/story")
    incoming.pop("published")

    assert find_related(incoming, store) == []
    store.close()
