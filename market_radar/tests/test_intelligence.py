from market_radar.intelligence import event_key, source_event

def test_event_key_is_stable_for_same_headline():
    assert event_key("Bitcoin ETF approval") == event_key("Bitcoin ETF approval")

def test_source_event_is_immediately_attributed_not_blocked():
    item = {"title": "Central bank statement", "source": "Official account", "link": "https://example.com/post"}
    result = source_event(item, "official_social")
    assert result["publication_status"] == "SOURCE_PUBLISHED"
    assert result["verification_status"] == "ATTRIBUTED_NOT_INDEPENDENTLY_VERIFIED"
    assert result["is_original_source"] is True
    assert result["source_url"] == item["link"]
