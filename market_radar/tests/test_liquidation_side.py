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
