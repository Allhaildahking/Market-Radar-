"""Free cross-asset reference quotes from Yahoo Finance's public chart endpoint.

These are indicative public quotes, not licensed exchange data. The adapter is
rate-limited locally, records source timestamps, and never labels a closed or
stale market as live.
"""
import asyncio
import logging
import time
from datetime import datetime, timezone
from urllib.parse import quote

import aiohttp

log = logging.getLogger("market_radar.market_context")
BASE_URL = "https://query2.finance.yahoo.com/v8/finance/chart/"
INTERVAL_SECONDS = 90
TIMEOUT = aiohttp.ClientTimeout(total=18, connect=6, sock_read=12)
SYMBOLS = {
    "DXY": {"ticker": "DX-Y.NYB", "label": "US Dollar Index", "unit": "index", "scale": 1.0},
    "US10Y": {"ticker": "^TNX", "label": "US 10-Year Treasury Yield", "unit": "percent", "scale": 1.0},
    "SPY": {"ticker": "SPY", "label": "S&P 500 ETF", "unit": "USD", "scale": 1.0},
    "QQQ": {"ticker": "QQQ", "label": "Nasdaq-100 ETF", "unit": "USD", "scale": 1.0},
    "GOLD_FUTURES": {"ticker": "GC=F", "label": "COMEX Gold Futures", "unit": "USD", "scale": 1.0},
}


def parse_chart_quote(payload, symbol, spec, now=None):
    chart = payload.get("chart") if isinstance(payload, dict) else None
    results = chart.get("result") if isinstance(chart, dict) else None
    if not results or not isinstance(results[0], dict):
        error = (chart or {}).get("error") if isinstance(chart, dict) else None
        raise ValueError(str(error or "Yahoo chart response contained no result")[:180])
    result = results[0]
    meta = result.get("meta") or {}
    indicators = result.get("indicators") or {}
    quote_rows = (indicators.get("quote") or [{}])[0]
    closes = [value for value in (quote_rows.get("close") or []) if isinstance(value, (int, float))]
    raw_price = meta.get("regularMarketPrice")
    if not isinstance(raw_price, (int, float)) and closes:
        raw_price = closes[-1]
    if not isinstance(raw_price, (int, float)) or raw_price <= 0:
        raise ValueError("Yahoo chart response contained no valid price")
    scale = float(spec.get("scale") or 1)
    price = float(raw_price) * scale
    raw_previous = meta.get("chartPreviousClose", meta.get("previousClose"))
    previous = float(raw_previous) * scale if isinstance(raw_previous, (int, float)) and raw_previous > 0 else None
    change_pct = ((price - previous) / previous * 100) if previous else None
    stamp = meta.get("regularMarketTime")
    if not isinstance(stamp, (int, float)):
        stamps = result.get("timestamp") or []
        stamp = stamps[-1] if stamps else None
    timestamp = int(stamp * 1000) if isinstance(stamp, (int, float)) else None
    now_ms = int((now or datetime.now(timezone.utc)).timestamp() * 1000)
    age = max(0, int((now_ms - timestamp) / 1000)) if timestamp else None
    market_state = str(meta.get("marketState") or "UNKNOWN").upper()
    stale = age is None or age > 1800
    status = "unavailable" if stale else "closed" if market_state == "CLOSED" else "live"
    return {
        "symbol": symbol,
        "ticker": spec["ticker"],
        "label": spec["label"],
        "unit": spec["unit"],
        "price": round(price, 4),
        "previous_close": round(previous, 4) if previous is not None else None,
        "change_pct": round(change_pct, 3) if change_pct is not None else None,
        "timestamp": timestamp,
        "quoteAgeSeconds": age,
        "marketState": market_state,
        "stale": stale,
        "status": status,
        "source": "Yahoo Finance public chart (query2)",
        "source_url": f"https://finance.yahoo.com/quote/{quote(spec['ticker'], safe='')}/",
    }


async def fetch_quote(session, symbol, spec):
    url = BASE_URL + quote(spec["ticker"], safe="")
    params = {"range": "1d", "interval": "5m"}
    headers = {"User-Agent": "MarketRadar/1.0 (cross-asset market context)", "Accept": "application/json"}
    async with session.get(url, params=params, headers=headers, timeout=TIMEOUT) as response:
        response.raise_for_status()
        payload = await response.json(content_type=None)
    return parse_chart_quote(payload, symbol, spec)


async def market_context_stream(session, hub, interval_seconds=INTERVAL_SECONDS):
    """Poll cross-asset public quotes and publish timestamped snapshots."""
    interval = max(60, int(interval_seconds))
    failures = {symbol: 0 for symbol in SYMBOLS}
    while True:
        started = time.perf_counter()
        results = await asyncio.gather(
            *(fetch_quote(session, symbol, spec) for symbol, spec in SYMBOLS.items()),
            return_exceptions=True,
        )
        status = {}
        for symbol, result in zip(SYMBOLS, results):
            if isinstance(result, asyncio.CancelledError):
                raise result
            if isinstance(result, Exception):
                failures[symbol] += 1
                status[symbol] = {"status": "error", "last_error": str(result)[:180], "consecutive_failures": failures[symbol]}
                log.warning("Cross-asset quote %s failed: %s", symbol, str(result)[:180])
                continue
            failures[symbol] = 0
            status[symbol] = {"status": result["status"], "last_success": datetime.now(timezone.utc).isoformat(), "source_timestamp": result["timestamp"], "quote_age_seconds": result["quoteAgeSeconds"], "market_state": result["marketState"], "consecutive_failures": 0}
            await hub.publish("ticker", result)
        hub.market_context_health = {
            "provider": "Yahoo Finance public chart endpoint",
            "state": "connected" if any(item.get("status") in {"live", "closed"} for item in status.values()) else "degraded",
            "interval_seconds": interval,
            "last_checked": datetime.now(timezone.utc).isoformat(),
            "last_cycle_ms": round((time.perf_counter() - started) * 1000, 2),
            "symbols": status,
            "coverage_note": "Public indicative quotes; not a licensed exchange feed or execution price.",
        }
        await asyncio.sleep(interval)
