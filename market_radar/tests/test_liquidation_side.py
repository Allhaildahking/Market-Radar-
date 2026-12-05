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
