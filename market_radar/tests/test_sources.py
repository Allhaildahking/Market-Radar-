from market_radar.sources import FEEDS


def test_official_bls_primary_sources_are_configured():
    feeds = {feed["name"]: feed for feed in FEEDS}
    employment = feeds["US BLS Employment Situation"]
    indicators = feeds["US BLS Principal Economic Indicators"]

    assert employment["url"] == "https://www.bls.gov/feed/empsit.rss"
    assert indicators["url"] == "https://www.bls.gov/feed/bls_latest.rss"
    assert employment["category"] == "economic_data"
    assert indicators["category"] == "economic_data"
