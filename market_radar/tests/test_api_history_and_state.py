import asyncio
from aiohttp.test_utils import TestClient, TestServer

from market_radar.api import build_app
from market_radar.stream import EventHub


class FakeStore:
    def __init__(self, items, stream_events=None):
        self.items = items
        self.stream_events = stream_events or []

    def latest_items(self, limit=50):
        return self.items[:limit]

    def latest_stream_events(self, limit=500):
        return self.stream_events[-limit:]

    def stream_events_after(self, after_id=0, limit=500):
        return [row for row in self.stream_events if row["id"] > after_id][:limit]


async def _request(app, path):
    client = TestClient(TestServer(app))
    await client.start_server()
    try:
        response = await client.get(path)
        assert response.status == 200
        return await response.json()
    finally:
        await client.close()


def test_news_keeps_previously_published_items_and_caps_at_200():
    now_old = "2026-11-01T10:00:00+00:00"
    items = [
        {"id": f"story-{i}", "published": now_old, "detected": now_old}
        for i in range(250)
    ]
    items += [
        {"id": "archive", "historical_seed": True},
        {"id": "stale-archive", "stale_archive": True},
        {"id": "legacy-fred-snapshot", "event_type": "macro_release_snapshot",
         "source": "Federal Reserve Economic Data", "published": "2026-12-05T11:13:00+00:00"},
    ]
    hub = EventHub()
    app = build_app(hub, FakeStore(items), object(), object())

    data = asyncio.run(_request(app, "/api/news?limit=500"))

    assert len(data["items"]) == 200
    assert data["items"][0]["id"] == "story-0"
    assert all(item["id"] not in {"archive", "stale-archive", "legacy-fred-snapshot"} for item in data["items"])


def test_market_state_returns_recent_liquidations_summary_and_tickers():
    async def scenario():
        hub = EventHub()
        await hub.publish("liquidation", {"id": "liq-1", "symbol": "BTCUSDT"})
        await hub.publish("liquidation_summary", {"total_usd": 1234})
        await hub.publish("ticker", {"symbol": "BTCUSDT", "price": 99000})
        app = build_app(hub, FakeStore([]), object(), object())
        data = await _request(app, "/api/market-state")
        assert data["liquidations"][0]["id"] == "liq-1"
        assert data["liquidation_summary"]["total_usd"] == 1234
        assert data["tickers"]["BTCUSDT"]["price"] == 99000

    asyncio.run(scenario())


def test_history_hides_legacy_fred_snapshot_but_advances_cursor():
    rows = [
        {"id": 10, "event": "news", "data": {"event_type": "macro_release_snapshot"}},
        {"id": 11, "event": "news", "data": {"event_type": "news", "title": "Current report"}},
    ]
    app = build_app(EventHub(), FakeStore([], rows), object(), object())
    data = asyncio.run(_request(app, "/api/history?limit=20"))
    assert data["count"] == 1
    assert data["events"][0]["id"] == 11
    assert data["cursor"] == 11
