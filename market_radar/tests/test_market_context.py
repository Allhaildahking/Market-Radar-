from datetime import datetime, timezone

from market_radar.market_context import SYMBOLS, parse_chart_quote


def _payload(price=4.25, previous=4.18, timestamp=1797364800, state="REGULAR"):
    return {"chart": {"result": [{
        "meta": {"regularMarketPrice": price, "chartPreviousClose": previous, "regularMarketTime": timestamp, "marketState": state},
        "timestamp": [timestamp], "indicators": {"quote": [{"close": [price]}]},
    }], "error": None}}

def test_treasury_yield_index_is_scaled_to_percent_and_attributed():
    quote = parse_chart_quote(_payload(), "US10Y", SYMBOLS["US10Y"], datetime.fromtimestamp(1797364800, timezone.utc))
    assert quote["price"] == 4.25
    assert quote["unit"] == "percent"
    assert quote["source"] == "Yahoo Finance public chart"
    assert quote["status"] == "live"

def test_cross_asset_quote_marks_closed_market_and_preserves_source_time():
    quote = parse_chart_quote(_payload(state="CLOSED"), "SPY", SYMBOLS["SPY"], datetime.fromtimestamp(1797364800, timezone.utc))
    assert quote["status"] == "closed"
    assert quote["timestamp"] == 1797364800000
    assert quote["change_pct"] > 0

def test_cross_asset_quote_rejects_missing_or_stale_prices():
    payload = _payload(timestamp=1797360000)
    quote = parse_chart_quote(payload, "DXY", SYMBOLS["DXY"], datetime.fromtimestamp(1797364800, timezone.utc))
    assert quote["stale"] is True
    assert quote["status"] == "unavailable"
