import pytest

from market_radar.liquidations import liquidation_side


@pytest.mark.parametrize(
    ("exchange_side", "expected"),
    [("SELL", "LONG LIQUIDATED"), ("BUY", "SHORT LIQUIDATED"),
     ("Sell", "LONG LIQUIDATED"), ("Buy", "SHORT LIQUIDATED")],
)
def test_liquidation_side_maps_closing_order_to_liquidated_position(exchange_side, expected):
    assert liquidation_side(exchange_side) == expected


def test_liquidation_side_rejects_unknown_exchange_value():
    with pytest.raises(ValueError):
        liquidation_side("UNKNOWN")


from market_radar.liquidations import next_reconnect_delay


def test_websocket_backoff_grows_after_short_flapping_connections():
    assert next_reconnect_delay(1, 3) == 2
    assert next_reconnect_delay(8, 12) == 16
    assert next_reconnect_delay(40, 5) == 60


def test_websocket_backoff_resets_only_after_stable_connection():
    assert next_reconnect_delay(32, 60) == 1
    assert next_reconnect_delay(32, 300) == 1


def test_liquidation_tracker_publishes_status_without_any_trade_events():
    import asyncio
    from market_radar.liquidations import LiquidationTracker
    from market_radar.stream import EventHub

    async def scenario():
        tracker = LiquidationTracker()
        hub = EventHub()
        tracker.set_connected("BINANCE", True)
        await tracker.publish_summary(hub)
        summary = hub.recent[-1]["data"]
        assert summary["stream_status"] == "live"
        assert summary["connected_sources"] == ["BINANCE"]
        assert summary["events"] == 0
        assert summary["total_usd"] == 0

        tracker.set_connected("BINANCE", False)
        await tracker.publish_summary(hub)
        assert hub.recent[-1]["data"]["stream_status"] == "reconnecting"
        assert hub.recent[-1]["data"]["connected_sources"] == []

    asyncio.run(scenario())


def test_liquidation_tracker_reports_rolling_totals_and_last_event_time():
    import asyncio
    import time
    from market_radar.liquidations import LiquidationTracker
    from market_radar.stream import EventHub

    async def scenario():
        tracker = LiquidationTracker()
        hub = EventHub()
        stamp = int(time.time() * 1000)
        tracker.set_connected("BYBIT", True)
        await tracker.record(hub, {
            "timestamp": stamp, "side": "LONG LIQUIDATED",
            "notional_usd": 2500, "exchange": "BYBIT",
        })
        await tracker.publish_summary(hub)
        summary = hub.recent[-1]["data"]
        assert summary["long_usd"] == 2500
        assert summary["short_usd"] == 0
        assert summary["total_usd"] == 2500
        assert summary["last_event_timestamp"] == stamp
        assert summary["sources"] == ["BYBIT"]

    asyncio.run(scenario())
