from datetime import datetime, timezone

from market_radar.market_context import parse_gold_api_quote, parse_yahoo_quote


def test_yahoo_parser_returns_timestamped_benchmark_quote():
    now = datetime.fromtimestamp(1797368400 + 60, tz=timezone.utc)
    result = parse_yahoo_quote({
        "chart": {"result": [{
            "meta": {
                "symbol": "SPY", "regularMarketPrice": 688.57,
                "previousClose": 686.20, "regularMarketTime": 1797368400,
                "regularMarketChangePercent": 0.345, "marketState": "REGULAR",
            }
        }], "error": None}
    }, "SPY", {"ticker": "SPY", "label": "S&P 500 ETF", "unit": "USD"}, now=now)

    assert result["price"] == 688.57
    assert result["previous_close"] == 686.2
    assert result["quoteAgeSeconds"] == 60
    assert result["status"] == "live"
    assert result["source"] == "Yahoo Finance public chart API"


def test_yahoo_closed_market_quote_is_distinguished_from_live():
    now = datetime.fromtimestamp(1797368400 + 3 * 3600, tz=timezone.utc)
    result = parse_yahoo_quote({
        "chart": {"result": [{
            "meta": {
                "symbol": "UUP", "regularMarketPrice": 30.26,
                "previousClose": 30.30, "regularMarketTime": 1797368400,
                "marketState": "CLOSED",
            }
        }], "error": None}
    }, "USD_PROXY", {"ticker": "UUP", "label": "USD ETF proxy", "unit": "USD"}, now=now)

    assert result["status"] == "closed"
    assert result["stale"] is False


def test_gold_api_parser_validates_timestamp_and_price():
    now = datetime(2026, 12, 16, 0, 21, tzinfo=timezone.utc)
    result = parse_gold_api_quote({
        "symbol": "XAU", "price": 3687.23,
        "updatedAt": "2026-12-16T00:20:34Z",
    }, now=now)

    assert result["symbol"] == "XAUUSD"
    assert result["price"] == 3687.23
    assert result["quoteAgeSeconds"] == 26
    assert result["status"] == "live"
