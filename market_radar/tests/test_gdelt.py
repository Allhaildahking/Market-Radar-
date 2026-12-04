import asyncio
from market_radar.gdelt import GDELTDiscovery

class Dummy:
    pass

def test_gdelt_targeted_search_queue_is_non_blocking():
    discovery = GDELTDiscovery(Dummy(), Dummy(), Dummy())
    accepted = discovery.enqueue({"id": "post-1", "title": "Federal Reserve announces emergency rate decision"})
    assert accepted is True
    queued = discovery.pending.get_nowait()
    assert queued["origin_id"] == "post-1"
    assert "Federal" in queued["query"]
    assert discovery.status()["pending_targeted_searches"] == 0

from market_radar.gdelt import parse_retry_after

def test_gdelt_retry_after_uses_long_cooldown_and_six_hour_cap():
    assert parse_retry_after("120") == 1800
    assert parse_retry_after("2") == 1800
    assert parse_retry_after("99999") == 21600
    assert parse_retry_after("invalid") == 1800
