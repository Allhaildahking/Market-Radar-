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
    assert quote["source"] == "Yahoo Finance public chart (query2)"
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
        return {
            "symbol": symbol, "price": 100.0, "timestamp": 1797364800000,
            "status": "live", "quoteAgeSeconds": 0, "marketState": "REGULAR",
            "change_pct": 0.1, "source": "test",
        }

    monkeypatch.setattr(market_context, "fetch_quote", fake_fetch)
    hub = Hub()

    async def scenario():
        task = asyncio.create_task(market_context.market_context_stream(object(), hub, 60))
        try:
            for _ in range(50):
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
