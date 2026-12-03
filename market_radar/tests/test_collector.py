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
