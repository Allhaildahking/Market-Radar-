from datetime import datetime, timezone

import pytest

from market_radar.market_context import SYMBOLS, parse_cnbc_quick_quote


def test_cnbc_quick_quote_prefers_fresher_extended_etf_price():
    payload = {
        "QuickQuoteResult": {
            "QuickQuote": [{
                "symbol": "SPY",
                "code": "0",
                "last": "688.57",
                "change": "-8.86",
                "change_pct": "-1.2704",
                "last_time_msec": "1797369000000",
                "previous_day_closing": "697.43",
                "curmktstatus": "POST_MKT",
                "realTime": "true",
                "ExtendedMktQuote": {
                    "last": "687.1001",
                    "change": "-1.4699",
                    "change_pct": "-0.2135",
                    "last_time_msec": "1797382154003",
                    "last_time": "2026-12-15T19:49:14.003-0500",
                },
            }]
        }
    }
    now = datetime.fromtimestamp(1797382200, timezone.utc)

    result = parse_cnbc_quick_quote(payload, "SPY", SYMBOLS["SPY"], now=now)

    assert result["price"] == 687.1001
    assert result["timestamp"] == 1797382154003
    assert result["status"] == "indicative"
    assert result["source"] == "CNBC public quote API (extended)"


def test_cnbc_quick_quote_parses_front_month_comex_gold_future():
    payload = {
        "QuickQuoteResult": {
            "QuickQuote": [{
                "symbol": "@GC.1",
                "code": "0",
                "last": "3718.60",
                "change": "-19.50",
                "change_pct": "-0.52",
                "last_time": "2026-12-15T19:40:22.000-0500",
                "last_time_msec": "1797381622000",
                "curmktstatus": "REG_MKT",
                "realTime": "false",
                "currencyCode": "USD",
            }]
        }
    }
    now = datetime.fromtimestamp(1797382200, timezone.utc)

    result = parse_cnbc_quick_quote(payload, "GOLD_FUTURES", SYMBOLS["GOLD_FUTURES"], now=now)

    assert result["price"] == 3718.6
    assert result["ticker"] == "@GC.1"
    assert result["status"] == "indicative"
    assert result["marketState"] == "REG_MKT"


def test_cnbc_quick_quote_rejects_unavailable_symbols():
    payload = {"QuickQuoteResult": {"QuickQuote": [{"symbol": "SPY", "code": "1"}]}}
    with pytest.raises(ValueError):
        parse_cnbc_quick_quote(payload, "SPY", SYMBOLS["SPY"])
