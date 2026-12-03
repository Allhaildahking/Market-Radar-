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
