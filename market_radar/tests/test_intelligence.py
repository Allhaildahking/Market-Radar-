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


def test_secondary_discovery_and_generic_webhooks_are_not_mislabelled_as_original():
    discovery = source_event({"title": "Article found by discovery", "source": "GDELT"}, "news_publisher")
    webhook = source_event({"title": "External alert", "source": "Unknown integration"}, "push_webhook")
    assert discovery["is_original_source"] is False
    assert webhook["is_original_source"] is False


def test_official_release_is_marked_as_original_source():
    result = source_event({"title": "Employment Situation", "source": "US BLS"}, "official_economic_release")
    assert result["is_original_source"] is True
