import os
import tempfile
import unittest
from datetime import datetime, timezone, timedelta

from aiohttp.test_utils import TestClient, TestServer

from market_radar.storage import Store
from market_radar.stream import EventHub
from market_radar.classifier import classify
from market_radar.latency import LatencyMetrics
from market_radar.api import build_app


class FakeCollector:
    source_health = {}


class FakeXIntel:
    def status(self):
        return {"enabled": False, "state": "disabled"}


class DurableStreamTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.temp.name, "radar.sqlite3")
        self.store = Store(self.path)
        await self.store.start_writer()

    async def asyncTearDown(self):
        await self.store.stop_writer()
        self.store.close()
        self.temp.cleanup()

    async def test_event_ids_survive_store_restart_and_preserve_types(self):
        hub = EventHub(store=self.store)
        first = await hub.publish("ticker", {"symbol": "BTCUSDT", "price": 99000})
        second = await hub.publish("liquidation", {"symbol": "BTCUSDT", "side": "SELL"})
        self.assertGreater(second, first)

        await self.store.stop_writer()
        self.store.close()
        self.store = Store(self.path)
        await self.store.start_writer()
        restarted = EventHub(store=self.store)
        third = await restarted.publish("news", {"title": "Fed decision"})
        snapshot = self.store.stream_replay_snapshot(first, 10)
        self.assertEqual([row["id"] for row in snapshot["events"]], [second, third])
        self.assertEqual([row["event"] for row in snapshot["events"]], ["liquidation", "news"])
        self.assertGreater(third, second)

    async def test_secondary_macro_snapshot_is_excluded_from_public_replay(self):
        hub = EventHub(store=self.store)
        await hub.publish("news", {"title": "Secondary monthly snapshot",
                                   "event_type": "macro_release_snapshot"})
        visible_id = await hub.publish("news", {"title": "Official market report"})
        high, rows, _ = await hub._replay(0, 10)
        self.assertEqual(high, visible_id)
        self.assertEqual([row["data"]["title"] for row in rows], ["Official market report"])

    async def test_initial_replay_returns_latest_bounded_window(self):
        hub = EventHub(store=self.store)
        ids = [await hub.publish("ticker", {"n": n}) for n in range(8)]
        high, rows, gap = await hub._replay(0, 3)
        self.assertEqual(high, ids[-1])
        self.assertEqual([row["id"] for row in rows], ids[-3:])
        self.assertIsNotNone(gap)

    async def test_classifier_returns_impact_assets_and_directional_bias(self):
        result = classify("Bitcoin ETF sees major inflows as BTC surges")
        self.assertIn(result.impact, {"LOW", "MEDIUM", "HIGH", "CRITICAL"})
        self.assertIn("CRYPTO", result.assets)
        self.assertEqual(result.bias, "BULLISH")

    async def test_stream_log_retention_keeps_latest_cursors_and_signals_gaps(self):
        self.store.stream_event_max_rows = 2
        hub = EventHub(store=self.store)
        ids = [await hub.publish("ticker", {"n": n}) for n in range(4)]
        bounds = self.store.stream_event_bounds()
        self.assertEqual(bounds, {"oldest": ids[-2], "latest": ids[-1]})
        high, rows, gap = await hub._replay(ids[0], 10)
        self.assertEqual(high, ids[-1])
        self.assertEqual([row["id"] for row in rows], ids[-2:])
        self.assertEqual(gap["reason"], "replay_gap")

    async def test_source_latency_flags_invalid_timestamps(self):
        metrics = LatencyMetrics()
        now = datetime.now(timezone.utc)
        good = metrics.record_source("test", now - timedelta(seconds=2), now)
        bad = metrics.record_source("broken", now + timedelta(seconds=1), now)
        self.assertTrue(good["timestamp_valid"])
        self.assertAlmostEqual(good["source_lag_ms"], 2000, delta=10)
        self.assertFalse(bad["timestamp_valid"])
        self.assertIsNone(bad["source_lag_ms"])

    async def test_news_endpoint_keeps_archived_items_and_caps_at_200(self):
        class NewsOnlyStore:
            def latest_items(self, limit):
                items = [
                    {"id": str(i), "title": f"Headline {i}",
                     "published": f"2026-12-05T09:{i % 60:02d}:00+00:00",
                     "historical_seed": 150 <= i < 155, "stale_archive": 155 <= i < 160}
                    for i in range(205)
                ]
                items.append({"id": "secondary", "title": "Secondary monthly snapshot",
                              "event_type": "macro_release_snapshot",
                              "published": "2026-12-05T10:00:00+00:00"})
                return items[:limit]

        app = build_app(EventHub(), NewsOnlyStore(), FakeCollector(), FakeXIntel())
        client = TestClient(TestServer(app))
        await client.start_server()
        try:
            response = await client.get("/api/news")
            self.assertEqual(response.status, 200)
            payload = await response.json()
            self.assertEqual(payload["count"], 200)
            self.assertEqual(payload["available"], 205)
            self.assertFalse(any(item.get("event_type") == "macro_release_snapshot" for item in payload["items"]))
            self.assertTrue(any(item["is_historical"] for item in payload["items"]))
            capped = await client.get("/api/news?limit=500")
            self.assertEqual((await capped.json())["count"], 200)
        finally:
            await client.close()

    async def test_history_read_token_and_origin_enforcement(self):
        await self.store.write("save_stream_event", "news", {"title": "Test"})
        await self.store.write("save_stream_event", "news", {
            "title": "Secondary monthly snapshot", "event_type": "macro_release_snapshot"
        })
        os.environ["MARKET_RADAR_READ_TOKEN"] = "test-secret"
        app = build_app(EventHub(store=self.store), self.store, FakeCollector(), FakeXIntel())
        client = TestClient(TestServer(app))
        await client.start_server()
        try:
            denied = await client.get("/api/history")
            self.assertEqual(denied.status, 401)
            allowed = await client.get("/api/history", headers={"Authorization": "Bearer test-secret"})
            self.assertEqual(allowed.status, 200)
            payload = await allowed.json()
            self.assertEqual(payload["count"], 1)
            self.assertEqual(payload["events"][0]["data"]["title"], "Test")
            self.assertEqual(payload["cursor"], 2)
            self.assertTrue(payload["durable"])
            bad_origin = await client.get("/api/history", headers={
                "Authorization": "Bearer test-secret", "Origin": "https://attacker.invalid"
            })
            self.assertEqual(bad_origin.status, 403)
        finally:
            await client.close()
            os.environ.pop("MARKET_RADAR_READ_TOKEN", None)


if __name__ == "__main__":
    unittest.main()
