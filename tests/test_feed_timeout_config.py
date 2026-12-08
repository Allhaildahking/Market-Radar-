import aiohttp

from market_radar.collector import feed_timeout_for


def test_source_specific_timeout_overrides_default():
    timeout = feed_timeout_for({"name": "Bloomberg Markets", "timeout_seconds": 12}, 8)
    assert isinstance(timeout, aiohttp.ClientTimeout)
    assert timeout.total == 12


def test_bls_timeout_keeps_existing_minimum():
    timeout = feed_timeout_for({"name": "US BLS CPI", "timeout_seconds": 12}, 8)
    assert timeout.total == 20


def test_ordinary_feeds_keep_global_default():
    timeout = feed_timeout_for({"name": "BBC World"}, 8)
    assert timeout.total == 8
