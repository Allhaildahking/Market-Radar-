from market_radar.sources import FEEDS


def test_official_bls_primary_sources_are_configured():
    feeds = {feed["name"]: feed for feed in FEEDS}
    employment = feeds["US BLS Employment Situation"]

    assert employment["url"] == "https://www.bls.gov/feed/empsit.rss"
    assert "US BLS Principal Economic Indicators" not in feeds
    assert employment["category"] == "economic_data"



def test_feed_names_and_urls_are_unique():
    names = [feed["name"] for feed in FEEDS]
    urls = [feed["url"] for feed in FEEDS]
    assert len(names) == len(set(names))
    assert len(urls) == len(set(urls))


def test_open_source_discovered_official_and_fx_feeds_are_configured():
    feeds = {feed["name"]: feed for feed in FEEDS}
    assert feeds["Bank of England"]["category"] == "central_bank"
    assert feeds["New York Fed Liberty Street Economics"]["category"] == "central_bank"
    assert feeds["FRED Blog"]["category"] == "economic_data"
    assert feeds["CNBC Economy"]["category"] == "markets_news"
    assert feeds["FXStreet"]["category"] == "markets_news"


def test_federal_reserve_primary_feed_uses_https():
    feeds = {feed["name"]: feed for feed in FEEDS}
    assert feeds["Federal Reserve"]["url"].startswith("https://")


def test_additional_global_publishers_and_discovery_feeds_are_configured():
    feeds = {feed["name"]: feed for feed in FEEDS}
    assert feeds["Fox News World"]["category"] == "world_news"
    assert feeds["Fox News World"]["preserve_source_copy"] is True
    assert feeds["Fox News Latest"]["preserve_source_copy"] is True
    assert feeds["Daily Mail World & News"]["category"] == "world_news"
    assert feeds["CNN (Google News discovery)"]["discovery_layer"] == "secondary"
