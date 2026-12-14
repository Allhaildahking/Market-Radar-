import asyncio
from market_radar.stream import EventHub

def test_event_hub_sequences_and_replays_events():
    async def scenario():
        hub = EventHub(replay_size=3, client_queue_size=2)
        await hub.publish("news", {"title": "first"})
        await hub.publish("liquidation", {"symbol": "BTCUSDT"})
        assert hub.sequence == 2
        assert [event["id"] for event in hub.recent] == [1, 2]
        assert hub.status()["replay_buffer"] == 2
    asyncio.run(scenario())

def test_sse_payload_carries_server_emit_timestamp_for_client_measurement():
    async def scenario():
        class Capture:
            body = b""
            async def write(self, body):
                self.body += body
        response = Capture()
        await EventHub._write(response, {
            "id": 7, "event": "news", "data": {"id": "evt-7"},
            "emitted_at": 1764720000.25,
        })
        assert b'"_radar_emitted_at":1764720000.25' in response.body
        assert b'event: news' in response.body
    asyncio.run(scenario())

def test_heartbeat_frame_does_not_advance_last_event_id():
    async def scenario():
        class Capture:
            body = b""
            async def write(self, body):
                self.body += body
        response = Capture()
        await EventHub._write(response, {
            "id": None, "event": "heartbeat", "data": {},
            "emitted_at": 1764720000.25,
        })
        assert b"event: heartbeat" in response.body
        assert b"id:" not in response.body
        assert b'"_radar_emitted_at":1764720000.25' in response.body
    asyncio.run(scenario())


def test_replay_plan_signals_when_requested_cursor_has_expired():
    hub = EventHub(replay_size=3)
    async def seed():
        for number in range(5):
            await hub.publish("news", {"n": number})
    asyncio.run(seed())
    high_water, replay, gap = hub.replay_plan(1)
    assert high_water == 5
    assert [packet["id"] for packet in replay] == [3, 4, 5]
    assert gap["reason"] == "replay_buffer_expired"
    assert gap["oldest_available"] == 3


def test_replay_plan_signals_when_replay_would_exceed_limit():
    hub = EventHub(replay_size=250)
    async def seed():
        for number in range(150):
            await hub.publish("news", {"n": number})
    asyncio.run(seed())
    high_water, replay, gap = hub.replay_plan(1, limit=100)
    assert high_water == 150
    assert len(replay) == 100
    assert replay[0]["id"] == 51
    assert gap["reason"] == "replay_limit_exceeded"


def test_initial_connection_signals_snapshot_recovery_when_replay_is_truncated():
    hub = EventHub(replay_size=250)
    async def seed():
        for number in range(150):
            await hub.publish("news", {"n": number})
    asyncio.run(seed())
    _, replay, gap = hub.replay_plan(0, limit=100)
    assert len(replay) == 100
    assert gap["reason"] == "initial_replay_truncated"


def test_internal_macro_release_snapshots_are_excluded_from_reader_replay():
    hub = EventHub(replay_size=10)
    async def seed():
        await hub.publish("news", {"title": "Real publisher headline", "event_type": "news"})
        await hub.publish("news", {"title": "FRED monthly snapshot", "event_type": "macro_release_snapshot"})
    asyncio.run(seed())
    _, replay, _ = hub.replay_plan(0)
    assert [packet["data"]["title"] for packet in replay] == ["Real publisher headline"]



def test_ticker_updates_are_live_and_never_saved_to_postgres(monkeypatch):
    class Store:
        def __init__(self): self.saved=[]
        def stream_event_bounds(self): return {"latest": 0}
        async def write(self, operation, event, data):
            self.saved.append((event, data))
            return len(self.saved)
    async def scenario():
        store = Store()
        hub = EventHub(store=store)
        monkeypatch.setattr("market_radar.stream.time.monotonic", lambda: 100.0)
        first = await hub.publish("ticker", {"symbol": "BTCUSDT", "price": 100})
        second = await hub.publish("ticker", {"symbol": "BTCUSDT", "price": 101})
        assert first is None and second is None
        assert store.saved == []
        assert hub.latest_tickers["BTCUSDT"]["price"] == 101
        assert hub.sequence == 0
    asyncio.run(scenario())


def test_health_status_does_not_query_postgres_after_hub_startup():
    class Store:
        calls = 0
        def stream_event_bounds(self):
            self.calls += 1
            return {"latest": 0, "oldest": 0}
    store = Store()
    hub = EventHub(store=store)
    assert store.calls == 1  # one startup cursor seed only
    hub.status()
    hub.status()
    assert store.calls == 1


def test_calendar_unchanged_payload_is_not_persisted_twice():
    class Store:
        def __init__(self): self.saved=[]
        def stream_event_bounds(self): return {"latest":0}
        async def write(self, operation, event, data):
            self.saved.append(data)
            return len(self.saved)
    async def scenario():
        store=Store()
        hub=EventHub(store=store)
        event={"id":"cal-1","title":"CPI","fetched_at":"first"}
        assert await hub.publish("calendar",event)==1
        assert await hub.publish("calendar",{**event,"fetched_at":"later"}) is None
        assert len(store.saved)==1
    asyncio.run(scenario())


def test_sse_replay_is_memory_only_even_when_store_exists():
    class Store:
        def stream_event_bounds(self): return {"latest": 0}
        async def write(self, operation, event, data): return 1
        def stream_replay_snapshot(self, *args, **kwargs):
            raise AssertionError("SSE reconnect must not query Postgres")
    async def scenario():
        hub = EventHub(store=Store())
        await hub.publish("news", {"title": "cached"})
        high, rows, gap = await hub._replay(0, 500)
        assert high == 1
        assert [row["data"]["title"] for row in rows] == ["cached"]
        assert gap is None
    asyncio.run(scenario())


def test_postgres_sse_cursor_uses_monotonic_process_epoch_not_database_identity(monkeypatch):
    class Store:
        def stream_event_bounds(self): return {"latest": 12}
        async def write(self, operation, event, data): return 13
        def enable_idle_mode(self): pass
    monkeypatch.setattr("market_radar.stream.time.time", lambda: 1765700000.0)
    hub = EventHub(store=Store())
    assert hub.sequence == 1765700000000


def test_epoch_based_sse_cursor_does_not_fake_an_initial_replay_gap():
    hub = EventHub(replay_size=10)
    hub.sequence = 1_797_239_366_352
    async def seed():
        await hub.publish("news", {"title": "one cached event"})
    asyncio.run(seed())
    high, rows, gap = hub.replay_plan(0, 100)
    assert high == 1_797_239_366_353
    assert len(rows) == 1
    assert gap is None
