from datetime import datetime, timezone

from market_radar.market_context import SYMBOLS, parse_cnbc_quote, parse_nasdaq_quote


def _nasdaq(price="$692.39", change="-5.04", change_pct="-0.72%"):
    return {"data": {"primaryData": {
        "lastSalePrice": price, "netChange": change, "percentageChange": change_pct,
        "lastTradeTimestamp": "Dec 15, 2026 3:26 PM ET", "isRealTime": True,
    }}}

def test_nasdaq_etf_quote_parses_price_change_and_eastern_timestamp():
    now = datetime(2026, 12, 15, 20, 30, tzinfo=timezone.utc)
    quote = parse_nasdaq_quote(_nasdaq(), "SPY", SYMBOLS["SPY"], now)
    assert quote["price"] == 692.39
    assert quote["change_pct"] == -0.72
    assert quote["previous_close"] == 697.43
    assert quote["status"] == "live"
    assert quote["timestamp"] == int(datetime(2026, 12, 15, 20, 26, tzinfo=timezone.utc).timestamp() * 1000)
    assert quote["source"] == "Nasdaq public quote API"

def test_nasdaq_quote_rejects_non_realtime_and_stale_values():
    payload = _nasdaq()
    payload["data"]["primaryData"]["isRealTime"] = False
    quote = parse_nasdaq_quote(payload, "SPY", SYMBOLS["SPY"], datetime(2026, 12, 15, 20, 30, tzinfo=timezone.utc))
    assert quote["status"] == "unavailable"

def test_cnbc_treasury_yield_quote_preserves_percent_and_timestamp():
    payload = {"FormattedQuoteResult": {"FormattedQuote": [{
        "symbol": "US10Y", "code": 0, "last": "4.831%",
        "last_time": "2026-12-15T15:27:10.000-0500", "change": "-0.028", "change_pct": "-0.5763%",
    }]}}
    now = datetime(2026, 12, 15, 20, 30, tzinfo=timezone.utc)
    quote = parse_cnbc_quote(payload, "US10Y", SYMBOLS["US10Y"], now)
    assert quote["price"] == 4.831
    assert quote["previous_close"] == 4.859
    assert quote["change_pct"] == -0.576
    assert quote["status"] == "live"
    assert quote["source"] == "CNBC public quote API"

def test_nasdaq_usd_and_gold_symbols_are_explicit_proxies():
    assert SYMBOLS["USD_PROXY"]["ticker"] == "UUP"
    assert "proxy" in SYMBOLS["USD_PROXY"]["label"].lower()
    assert SYMBOLS["GOLD_ETF"]["ticker"] == "GLD"
    assert "proxy" in SYMBOLS["GOLD_ETF"]["label"].lower()

def test_market_context_worker_starts_publishes_and_reports_health(monkeypatch):
    import asyncio
    from market_radar import market_context

    class Hub:
        def __init__(self):
            self.published = []
            self.market_context_health = {}
        async def publish(self, event, data):
            self.published.append((event, data))

    async def fake_fetch(_session, symbol, spec):
        return {"symbol": symbol, "price": 100.0, "timestamp": 1797364800000,
            "status": "live", "quoteAgeSeconds": 0, "marketState": "REGULAR",
            "change_pct": 0.1, "source": "test"}

    monkeypatch.setattr(market_context, "fetch_quote", fake_fetch)
    hub = Hub()

    async def scenario():
        task = asyncio.create_task(market_context.market_context_stream(object(), hub, 60))
        try:
            for _ in range(700):
                if hub.market_context_health.get("symbols"):
                    break
                await asyncio.sleep(0.01)
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    asyncio.run(scenario())
    assert len(hub.published) == len(SYMBOLS)
    assert hub.market_context_health["state"] == "connected"
    assert set(hub.market_context_health["symbols"]) == set(SYMBOLS)
