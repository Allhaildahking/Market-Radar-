import asyncio
from aiohttp.test_utils import TestClient, TestServer
from market_radar.api import build_app
from market_radar.storage import Store
from market_radar.stream import EventHub

class Collector:
    source_health = {}

class XIntel:
    def status(self):
        return {"enabled": False}

def test_authenticated_push_ingestion_publishes_source_event(tmp_path, monkeypatch):
    async def scenario():
        monkeypatch.setenv("INGEST_BEARER_TOKEN", "test-secret")
        store = Store(str(tmp_path / "api.sqlite3"))
        hub = EventHub()
        app = build_app(hub, store, Collector(), XIntel())
        client = TestClient(TestServer(app))
        await client.start_server()
        payload = {
            "source": "X @official", "platform": "x", "author": "official",
            "title": "Central bank announces emergency policy decision",
            "link": "https://x.com/official/status/123",
        }
        denied = await client.post("/api/ingest", json=payload)
        assert denied.status == 401
        invalid_url = await client.post(
            "/api/ingest", json={**payload, "link": "https://"},
            headers={"Authorization": "Bearer test-secret"},
        )
        assert invalid_url.status == 422
        accepted = await client.post("/api/ingest", json=payload, headers={"Authorization": "Bearer test-secret"})
        assert accepted.status == 202
        assert any(packet["event"] == "news" for packet in hub.recent)
        await client.close()
        store.close()
    asyncio.run(scenario())

def test_sse_response_has_cors_headers_before_stream_starts(tmp_path):
    async def scenario():
        store = Store(str(tmp_path / "sse.sqlite3"))
        hub = EventHub()
        app = build_app(hub, store, Collector(), XIntel())
        client = TestClient(TestServer(app))
        await client.start_server()
        response = await client.get(
            "/api/stream",
            headers={"Origin": "https://market-radar-web.onrender.com"},
        )
        assert response.status == 200
        assert response.headers.get("Access-Control-Allow-Origin") == "https://market-radar-web.onrender.com"
        response.close()
        await client.close()
        store.close()
    asyncio.run(scenario())
