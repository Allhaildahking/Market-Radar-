"""Free public cross-asset quote context from Nasdaq and CNBC.

Nasdaq provides indicative real-time ETF quotes (SPY, QQQ, UUP and GLD).
CNBC provides the US 10-year Treasury yield. UUP/GLD are ETF proxies, not the
DXY index or spot gold. Quotes are timestamped and never treated as execution
prices. Crypto remains on Binance's existing spot feed.
"""
import asyncio
import logging
import time
from datetime import datetime, timezone
from urllib.parse import quote
from zoneinfo import ZoneInfo

import aiohttp

log = logging.getLogger("market_radar.market_context")
INTERVAL_SECONDS = 90
TIMEOUT = aiohttp.ClientTimeout(total=15, connect=5, sock_read=10)
NASDAQ_BASE = "https://api.nasdaq.com/api/quote/"
CNBC_URL = "https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
    "Accept": "application/json,text/plain,*/*",
    "Origin": "https://www.nasdaq.com",
}
SYMBOLS = {
    "USD_PROXY": {"ticker": "UUP", "label": "USD ETF proxy (UUP)", "unit": "USD", "provider": "nasdaq", "asset_class": "etf"},
    "US10Y": {"ticker": "US10Y", "label": "US 10-Year Treasury Yield", "unit": "percent", "provider": "cnbc"},
    "SPY": {"ticker": "SPY", "label": "S&P 500 ETF", "unit": "USD", "provider": "nasdaq", "asset_class": "etf"},
    "QQQ": {"ticker": "QQQ", "label": "Nasdaq-100 ETF", "unit": "USD", "provider": "nasdaq", "asset_class": "etf"},
    "GOLD_ETF": {"ticker": "GLD", "label": "Gold ETF proxy (GLD)", "unit": "USD", "provider": "nasdaq", "asset_class": "etf"},
}


def _number(value):
    if value is None:
        return None
    text = str(value).strip().replace(",", "").replace("$", "").replace("%", "")
    if text in {"", "N/A", "--", "null"}:
        return None
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _utc_ms(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return int(parsed.astimezone(timezone.utc).timestamp() * 1000)
    except (TypeError, ValueError, OverflowError):
        return None


def parse_nasdaq_quote(payload, symbol, spec, now=None):
    data = payload.get("data") if isinstance(payload, dict) else None
    primary = data.get("primaryData") if isinstance(data, dict) else None
    if not isinstance(primary, dict):
        raise ValueError("Nasdaq quote response contained no primary data")
    price = _number(primary.get("lastSalePrice"))
    if price is None or price <= 0:
        raise ValueError("Nasdaq quote response contained no valid price")
    timestamp_text = primary.get("lastTradeTimestamp")
    try:
        stamp = datetime.strptime(timestamp_text, "%b %d, %Y %I:%M %p ET").replace(tzinfo=ZoneInfo("America/New_York"))
        timestamp = int(stamp.astimezone(timezone.utc).timestamp() * 1000)
    except (TypeError, ValueError):
        timestamp = None
    now_ms = int((now or datetime.now(timezone.utc)).timestamp() * 1000)
    age = max(0, int((now_ms - timestamp) / 1000)) if timestamp else None
    change_pct = _number(primary.get("percentageChange"))
    change = _number(primary.get("netChange"))
    previous = price - change if change is not None else (price / (1 + change_pct / 100) if change_pct is not None and change_pct > -100 else None)
    real_time = primary.get("isRealTime") is True
    stale = age is None or age > 1800 or not real_time
    return {
        "symbol": symbol, "ticker": spec["ticker"], "label": spec["label"], "unit": spec["unit"],
        "price": round(price, 4), "previous_close": round(previous, 4) if previous is not None else None,
        "change_pct": round(change_pct, 3) if change_pct is not None else None,
        "timestamp": timestamp, "quoteAgeSeconds": age, "marketState": "REGULAR" if real_time else "UNKNOWN",
        "stale": stale, "status": "unavailable" if stale else "live",
        "source": "Nasdaq public quote API", "source_url": f"https://www.nasdaq.com/market-activity/etf/{spec['ticker'].lower()}",
    }


def parse_cnbc_quote(payload, symbol, spec, now=None):
    rows = (((payload or {}).get("FormattedQuoteResult") or {}).get("FormattedQuote") or [])
    row = next((item for item in rows if item.get("symbol") == spec["ticker"]), None)
    if not isinstance(row, dict) or row.get("code") not in (0, "0"):
        raise ValueError("CNBC quote response contained no valid Treasury yield")
    price = _number(row.get("last"))
    if price is None or price <= 0:
        raise ValueError("CNBC quote response contained no valid yield")
    timestamp = _utc_ms(row.get("last_time"))
    now_ms = int((now or datetime.now(timezone.utc)).timestamp() * 1000)
    age = max(0, int((now_ms - timestamp) / 1000)) if timestamp else None
    change = _number(row.get("change"))
    previous = price - change if change is not None else None
    change_pct = _number(row.get("change_pct"))
    if change_pct is None and previous and previous > 0:
        change_pct = (price - previous) / previous * 100
    stale = age is None or age > 1800
    return {
        "symbol": symbol, "ticker": spec["ticker"], "label": spec["label"], "unit": spec["unit"],
        "price": round(price, 4), "previous_close": round(previous, 4) if previous is not None else None,
        "change_pct": round(change_pct, 3) if change_pct is not None else None,
        "timestamp": timestamp, "quoteAgeSeconds": age, "marketState": "REGULAR",
        "stale": stale, "status": "unavailable" if stale else "live",
        "source": "CNBC public quote API", "source_url": "https://www.cnbc.com/quotes/US10Y",
    }


async def fetch_quote(session, symbol, spec):
    if spec["provider"] == "nasdaq":
        url = NASDAQ_BASE + quote(spec["ticker"], safe="") + "/info"
        params = {"assetclass": spec.get("asset_class", "etf")}
        async with session.get(url, params=params, headers=HEADERS, timeout=TIMEOUT) as response:
            response.raise_for_status()
            payload = await response.json(content_type=None)
        return parse_nasdaq_quote(payload, symbol, spec)
    params = {"symbols": spec["ticker"], "requestMethod": "quick", "noform": "1", "partnerId": "2", "fund": "1", "exthrs": "1"}
    async with session.get(CNBC_URL, params=params, headers=HEADERS, timeout=TIMEOUT) as response:
        response.raise_for_status()
        payload = await response.json(content_type=None)
    return parse_cnbc_quote(payload, symbol, spec)


async def market_context_stream(session, hub, interval_seconds=INTERVAL_SECONDS):
    """Poll cross-asset public quotes serially to respect free provider limits."""
    interval = max(60, int(interval_seconds))
    failures = {symbol: 0 for symbol in SYMBOLS}
    while True:
        started = time.perf_counter()
        status = {}
        # Serial requests avoid tripping public provider limits with a burst of
        # five simultaneous requests on Render's shared outbound IP.
        for symbol, spec in SYMBOLS.items():
            try:
                result = await fetch_quote(session, symbol, spec)
                failures[symbol] = 0
                status[symbol] = {"status": result["status"], "last_success": datetime.now(timezone.utc).isoformat(), "source_timestamp": result["timestamp"], "quote_age_seconds": result["quoteAgeSeconds"], "market_state": result["marketState"], "provider": result["source"], "consecutive_failures": 0}
                await hub.publish("ticker", result)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                failures[symbol] += 1
                status[symbol] = {"status": "error", "last_error": str(exc)[:180], "consecutive_failures": failures[symbol], "provider": "CNBC public quote API" if spec["provider"] == "cnbc" else "Nasdaq public quote API"}
                log.warning("Cross-asset quote %s failed: %s", symbol, str(exc)[:180])
            await asyncio.sleep(1)
        healthy = sum(item.get("status") == "live" for item in status.values())
        hub.market_context_health = {
            "provider": "Nasdaq public quote API + CNBC US10Y quote API",
            "state": "connected" if healthy == len(SYMBOLS) else "degraded",
            "interval_seconds": interval,
            "last_checked": datetime.now(timezone.utc).isoformat(),
            "last_cycle_ms": round((time.perf_counter() - started) * 1000, 2),
            "symbols": status,
            "coverage_note": "UUP is a USD ETF proxy, GLD is a gold ETF proxy, SPY/QQQ are equity ETFs, and US10Y is a Treasury yield quote. These are public indicative quotes, not execution prices or the DXY/spot-gold indices.",
        }
        await asyncio.sleep(interval)
