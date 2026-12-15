import asyncio
from aiohttp.test_utils import TestClient, TestServer

from market_radar.api import build_app
from market_radar.stream import EventHub


class FakeStore:
    def __init__(self, items):
        self.items = items

    def latest_items(self, limit=50):
        return self.items[:limit]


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
    ]
    hub = EventHub()
    app = build_app(hub, FakeStore(items), object(), object())

    data = asyncio.run(_request(app, "/api/news?limit=500"))

    assert len(data["items"]) == 200
    assert data["items"][0]["id"] == "story-0"
    assert all(item["id"] not in {"archive", "stale-archive"} for item in data["items"])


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


def test_news_places_undated_bootstrap_below_dated_stories_and_hides_internal_summary():
    items = [
        {"id": "undated", "historical_seed": True,
         "detected": "2026-12-05T15:00:00+00:00",
         "summary": "Existing listing captured during initial official-source bootstrap."},
        {"id": "dated", "published": "2026-12-05T11:23:00+00:00",
         "detected": "2026-12-05T11:23:01+00:00", "summary": "Fresh publisher report."},
    ]
    app = build_app(EventHub(), FakeStore(items), object(), object())
    data = asyncio.run(_request(app, "/api/news?limit=20"))
    assert [item["id"] for item in data["items"]] == ["dated", "undated"]
    assert data["items"][1]["summary"] == ""


def test_news_reclassifies_legacy_cftc_housekeeping_as_low_business_coverage():
    items = [{
        "id": "old-cftc-order",
        "source": "U.S. CFTC",
        "title": "CFTC Secures Court Order Directing Louisiana Man in Civil Fraud Case",
        "summary": "Routine civil fraud enforcement action.",
        "category": "Macro",
        "level": "HIGH",
        "score": 88,
        "published": "2026-12-05T10:00:00+00:00",
    }]
    app = build_app(EventHub(), FakeStore(items), object(), object())
    data = asyncio.run(_request(app, "/api/news?limit=20"))
    story = data["items"][0]
    assert story["category"] == "Business"
    assert story["level"] == "LOW"
    assert 0 <= story["score"] <= 15
    assert story["scoring_model"] == "weighted_v2"


def test_calendar_api_hides_legacy_statistics_canada_boilerplate():
    hub = EventHub()
    hub.calendar_events = {
        "junk": {
            "id": "junk", "title": "This list is compiled for planning purposes only.",
            "source": "Statistics Canada", "starts_at": "2026-12-05T13:30:00+00:00",
        },
        "valid": {
            "id": "valid", "title": "Labour Force Survey, November 2026",
            "source": "Statistics Canada", "starts_at": "2026-12-05T13:30:00+00:00",
        },
    }
    app = build_app(hub, FakeStore([]), object(), object())
    data = asyncio.run(_request(app, "/api/calendar"))
    assert [event["id"] for event in data["events"]] == ["valid"]


def test_market_state_uses_only_in_memory_data_and_never_queries_store():
    class NoQueryStore(FakeStore):
        def latest_stream_events_by_type(self, event_types, limit=100):
            raise AssertionError("dashboard refresh must not query Postgres")
        def latest_stream_events(self, limit=500):
            raise AssertionError("dashboard refresh must not query Postgres")

    async def scenario():
        hub = EventHub()
        await hub.publish("liquidation", {"id": "liq-live", "symbol": "BTCUSDT"})
        await hub.publish("liquidation_summary", {"total_usd": 4567})
        await hub.publish("ticker", {"symbol": "BTCUSDT", "price": 101000})
        app = build_app(hub, NoQueryStore([]), object(), object())
        data = await _request(app, "/api/market-state")
        assert data["liquidations"][0]["id"] == "liq-live"
        assert data["liquidation_summary"]["total_usd"] == 4567
        assert data["tickers"]["BTCUSDT"]["price"] == 101000

    asyncio.run(scenario())


def test_api_root_identifies_the_service():
    app = build_app(EventHub(), FakeStore([]), object(), object())
    data = asyncio.run(_request(app, "/"))
    assert data == {
        "service": "market-radar-api",
        "status": "ok",
        "health": "/health",
    }


def test_sources_api_exposes_bluesky_and_fred_health_without_mislabeling_provider():
    class Collector:
        source_health = {
            "FRED Employment CSV": {
                "status": "standby", "standby_reason": "BLS API is primary fallback",
            },
            "BLS Employment Time Series": {
                "status": "ok", "last_success": "2026-12-13T21:00:00+00:00",
                "data_period": "2026-11", "attached_events": 1,
            }
        }

    class Bluesky:
        def status(self):
            return {
                "enabled": True, "state": "connected", "platform": "bluesky",
                "published": 12, "source_health": {"bitcoin": {"status": "ok"}},
            }

    app = build_app(EventHub(), FakeStore([]), Collector(), Bluesky())
    data = asyncio.run(_request(app, "/api/sources"))

    assert data["bluesky"]["platform"] == "bluesky"
    assert data["bluesky"]["published"] == 12
    assert data["bls_employment"]["status"] == "ok"
    assert data["bls_employment"]["data_period"] == "2026-11"
    assert data["fred_employment"]["status"] == "standby"
    # X is explicitly disabled; Bluesky is reported under its own provider name.
    assert data["x"]["state"] == "disabled"
    assert data["x"]["platform"] == "x"
    assert "not an X feed" in data["x"]["configuration_message"]
    assert data["market_context"]["state"] == "connecting"


def test_health_check_does_not_query_database():
    class NoQueryStore(FakeStore):
        def stream_event_bounds(self):
            raise AssertionError("health check must not query Postgres")
    class Collector:
        source_health = {}
    class Bluesky:
        def status(self): return {"enabled": False, "state": "disabled"}
    app = build_app(EventHub(), NoQueryStore([]), Collector(), Bluesky())
    data = asyncio.run(_request(app, "/health"))
    assert data["stream"]["ticker_storage"] == "memory_only"
    assert data["stream"]["durable_replay"] is False


def test_news_default_snapshot_is_prebuilt_and_served_without_reenrichment():
    class CountingStore(FakeStore):
        def __init__(self, items):
            super().__init__(items)
            self.reads = 0
        def latest_items(self, limit=50):
            self.reads += 1
            return super().latest_items(limit)

    async def scenario():
        store = CountingStore([{
            "id": "cached-story", "source": "BBC Business",
            "title": "Central bank holds interest rates",
            "summary": "The policy committee announced its decision.",
            "published": "2026-12-15T12:00:00+00:00",
        }])
        app = build_app(EventHub(), store, object(), object())
        client = TestClient(TestServer(app))
        await client.start_server()
        try:
            # Startup builds the full snapshot once. The request returns the
            # serialized cache instead of re-running analysis for every story.
            assert store.reads == 1
            response = await client.get("/api/news?limit=200")
            assert response.status == 200
            data = await response.json()
            assert data["items"][0]["id"] == "cached-story"
            assert store.reads == 1
        finally:
            await client.close()

    asyncio.run(scenario())
