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
