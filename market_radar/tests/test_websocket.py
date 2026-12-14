from datetime import datetime, timezone

from market_radar.collector import normalize
from market_radar.websocket import (
    event_from_ws_payload, load_websocket_feeds, next_reconnect_delay,
)


def test_websocket_event_maps_to_canonical_contract_and_matches_rss():
    ws_event = event_from_ws_payload("Exchange Wire", {
        "headline": "Fed announces emergency rate decision",
        "url": "https://example.com/story?utm_campaign=push",
        "published_at": "2026-12-05T14:00:00Z",
        "summary": "Official statement",
    })
    rss_item = normalize("Publisher RSS", {
        "title": "Fed announces emergency rate decision",
        "link": "http://example.com/story/",
        "published": "Sat, 05 Dec 2026 14:00:00 GMT",
    })
    assert ws_event is not None
    assert ws_event.transport == "ws"
    assert ws_event.source == "Exchange Wire"
    assert ws_event.dedupe_key == rss_item["dedupe_key"]


def test_websocket_config_rejects_non_websocket_urls():
    assert load_websocket_feeds("") == []
    assert load_websocket_feeds("not-json") == []
    assert load_websocket_feeds('[{"name":"bad","url":"https://example.com"}]') == []
    assert load_websocket_feeds('[{"name":"bad","url":"wss://"}]') == []
    assert load_websocket_feeds('[{"name":"wire","url":"wss://example.com/ws"}]')[0]["name"] == "wire"


def test_websocket_reconnect_backoff_is_bounded():
    assert next_reconnect_delay(1.0, 0.2) == 1.2
    assert next_reconnect_delay(60.0, 0.5) == 30.0


def test_adapter_reconnects_after_socket_failure_and_keeps_rss_independent(monkeypatch):
    import asyncio
    import json
    from market_radar.websocket import run_ws_adapter

    attempts = {"count": 0}

    class Socket:
        def __init__(self):
            self.sent = False
        async def __aenter__(self):
            return self
        async def __aexit__(self, *_args):
            return False
        def __aiter__(self):
            return self
        async def __anext__(self):
            if not self.sent:
                self.sent = True
                return json.dumps({"title": "Fed decision", "url": "https://example.com/fed"})
            await asyncio.Future()

    class Context:
        async def __aenter__(self):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise OSError("simulated socket outage")
            return await Socket().__aenter__()
        async def __aexit__(self, *_args):
            return False

    def fake_connect(*_args, **_kwargs):
        return Context()

    real_sleep = asyncio.sleep
    async def fast_sleep(_delay):
        await real_sleep(0)

    monkeypatch.setattr("market_radar.websocket.websockets.connect", fake_connect)
    monkeypatch.setattr("market_radar.websocket.asyncio.sleep", fast_sleep)

    async def scenario():
        queue = asyncio.Queue(maxsize=5)
        task = asyncio.create_task(run_ws_adapter(
            {"name": "test-wire", "url": "wss://example.test/ws"}, queue
        ))
        try:
            event = await asyncio.wait_for(queue.get(), timeout=1)
            assert event.title == "Fed decision"
            assert attempts["count"] >= 2
            queue.task_done()
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(scenario())


def test_shared_market_event_queue_publishes_cross_transport_story_once(tmp_path, monkeypatch):
    import asyncio
    from datetime import datetime, timezone
    from market_radar.events import market_event
    from market_radar.storage import Store
    from market_radar.stream import EventHub
    from market_radar.websocket import market_event_worker

    class Telegram:
        def __init__(self):
            self.sent = []
        async def send(self, message):
            self.sent.append(message)

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "test-chat")

    async def scenario():
        store = Store(str(tmp_path / "shared-queue.sqlite3"))
        await store.start_writer()
        hub, telegram = EventHub(), Telegram()
        queue = asyncio.Queue(maxsize=10)
        worker = asyncio.create_task(market_event_worker(queue, store, hub, telegram, "MEDIUM"))
        now = datetime.now(timezone.utc)
        await queue.put(market_event(
            "Reuters", "rss", "Federal Reserve cuts policy rate unexpectedly after emergency meeting",
            "https://www.reuters.com/markets/fed-policy-rate?utm_source=rss", published_at=now, detected_at=now,
            payload={"level": "HIGH", "score": 92, "assets": ["RATES"], "reason": "confirmed policy decision", "delay": "0.1s", "source_type": "central_bank"},
        ))
        await queue.put(market_event(
            "Reuters wire", "ws", "Federal Reserve cuts policy rate unexpectedly after emergency meeting",
            "http://www.reuters.com/markets/fed-policy-rate/", published_at=now, detected_at=now,
            payload={"level": "HIGH", "score": 92, "assets": ["RATES"], "reason": "confirmed policy decision", "delay": "0.1s", "source_type": "websocket_publisher"},
        ))
        await asyncio.wait_for(queue.join(), timeout=2)
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        assert len(store.latest_items(10)) == 1
        assert len([packet for packet in hub.recent if packet["event"] == "news"]) == 1
        pending_alerts = store.pending_telegram_alerts()
        assert len(pending_alerts) == 1
        assert pending_alerts[0]["message"].startswith("🔴 <b>MARKET RADAR")
        await store.stop_writer()
        store.close()

    asyncio.run(scenario())
