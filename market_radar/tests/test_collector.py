from market_radar.collector import clean_text, normalize

def test_clean_text_collapses_whitespace_and_html():
    assert clean_text("<b>Fed</b>   signals\n patience") == "Fed signals patience"

def test_normalize_keeps_original_link_and_classification():
    item = normalize("Test Publisher", {
        "title": "Bitcoin ETF sees major inflows",
        "summary": "<p>Fresh market data</p>",
        "link": "https://example.com/story",
    })
    assert item is not None
    assert item["link"] == "https://example.com/story"
    assert "CRYPTO" in item["assets"]
    assert item["source"] == "Test Publisher"


from market_radar.collector import published_is_fresh
from datetime import datetime, timezone, timedelta


def test_published_is_fresh_rejects_missing_and_old_timestamps():
    assert not published_is_fresh(None)
    assert not published_is_fresh((datetime.now(timezone.utc) - timedelta(days=3)).isoformat())
    assert published_is_fresh(datetime.now(timezone.utc).isoformat())
