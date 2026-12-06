from market_radar.sources import FEEDS


def test_official_bls_primary_sources_are_configured():
    feeds = {feed["name"]: feed for feed in FEEDS}
    employment = feeds["US BLS Employment Situation"]
    indicators = feeds["US BLS Principal Economic Indicators"]

    assert employment["url"] == "https://www.bls.gov/feed/empsit.rss"
    assert indicators["url"] == "https://www.bls.gov/feed/bls_latest.rss"
    assert employment["category"] == "economic_data"
    assert indicators["category"] == "economic_data"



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
