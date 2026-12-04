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
