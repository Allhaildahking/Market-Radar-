"""Free cross-asset quotes with CNBC and Gold-API fallbacks.

Nasdaq/CNBC remain primary for ETF and Treasury quotes. CNBC's public quick
quote service is the fallback for ETFs and the front-month COMEX gold future.
Gold-API provides an indicative XAU/USD spot quote. None of these public
quotes are execution prices."""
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
CNBC_QUICK_URL = "https://quote.cnbc.com/quote-html-webservice/quote.htm"
YAHOO_BASE = "https://query1.finance.yahoo.com/v8/finance/chart/"
GOLD_API_URL = "https://api.gold-api.com/price/XAU"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
    "Accept": "application/json,text/plain,*/*",
    "Origin": "https://www.nasdaq.com",
}
YAHOO_HEADERS = {
    "User-Agent": HEADERS["User-Agent"],
    "Accept": "application/json,text/plain,*/*",
    "Referer": "https://finance.yahoo.com/",
}
VALID_QUOTE_STATES = {"live", "indicative", "closed"}
SYMBOLS = {
    "USD_PROXY": {"ticker": "UUP", "label": "USD ETF proxy (UUP)", "unit": "USD", "provider": "nasdaq", "asset_class": "etf", "fallback": "cnbc_quick"},
    "US10Y": {"ticker": "US10Y", "label": "US 10-Year Treasury Yield", "unit": "percent", "provider": "cnbc", "fallback": "cnbc_quick"},
    "SPY": {"ticker": "SPY", "label": "S&P 500 ETF", "unit": "USD", "provider": "nasdaq", "asset_class": "etf", "fallback": "cnbc_quick"},
    "QQQ": {"ticker": "QQQ", "label": "Nasdaq-100 ETF", "unit": "USD", "provider": "nasdaq", "asset_class": "etf", "fallback": "cnbc_quick"},
    "GOLD_ETF": {"ticker": "GLD", "label": "Gold ETF proxy (GLD)", "unit": "USD", "provider": "nasdaq", "asset_class": "etf", "fallback": "cnbc_quick"},
    "GOLD_FUTURES": {"ticker": "@GC.1", "label": "COMEX gold futures (front month)", "unit": "USD", "provider": "cnbc_quick"},
    "XAUUSD": {"ticker": "XAU", "label": "Gold spot (XAU/USD)", "unit": "USD", "provider": "gold_api"},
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


def _quote_status(age, market_state="UNKNOWN", max_age_seconds=1800):
    if age is None:
        return "unavailable"
    if market_state == "CLOSED":
        return "closed" if age <= 86400 else "unavailable"
    if age > max_age_seconds:
        return "unavailable"
    return "live" if market_state == "REGULAR" else "indicative"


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
    status = "live" if age is not None and age <= 1800 and real_time else "unavailable"
    return {
        "symbol": symbol, "ticker": spec["ticker"], "label": spec["label"], "unit": spec["unit"],
        "price": round(price, 4), "previous_close": round(previous, 4) if previous is not None else None,
        "change_pct": round(change_pct, 3) if change_pct is not None else None,
        "timestamp": timestamp, "quoteAgeSeconds": age, "marketState": "REGULAR" if real_time else "UNKNOWN",
        "stale": status == "unavailable", "status": status,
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
    status = "live" if age is not None and age <= 1800 else "unavailable"
    return {
        "symbol": symbol, "ticker": spec["ticker"], "label": spec["label"], "unit": spec["unit"],
        "price": round(price, 4), "previous_close": round(previous, 4) if previous is not None else None,
        "change_pct": round(change_pct, 3) if change_pct is not None else None,
        "timestamp": timestamp, "quoteAgeSeconds": age, "marketState": "REGULAR",
        "stale": status == "unavailable", "status": status,
        "source": "CNBC public quote API", "source_url": "https://www.cnbc.com/quotes/US10Y",
    }


def parse_cnbc_quick_quote(payload, symbol, spec, now=None):
    rows = (((payload or {}).get("QuickQuoteResult") or {}).get("QuickQuote") or [])
    row = next((item for item in rows if item.get("symbol") == spec["ticker"]), None)
    if not isinstance(row, dict) or row.get("code") not in (0, "0"):
        raise ValueError("CNBC quick quote response contained no valid quote")

    quote_row = row
    extended = row.get("ExtendedMktQuote")
    if isinstance(extended, dict):
        main_stamp = _number(row.get("last_time_msec")) or (_utc_ms(row.get("last_time")) or 0)
        extended_stamp = _number(extended.get("last_time_msec")) or (_utc_ms(extended.get("last_time")) or 0)
        if extended_stamp > main_stamp:
            quote_row = extended

    price = _number(quote_row.get("last"))
    if price is None or price <= 0:
        raise ValueError("CNBC quick quote response contained no valid price")
    timestamp = _number(quote_row.get("last_time_msec"))
    if timestamp is None:
        timestamp = _utc_ms(quote_row.get("last_time"))
    else:
        timestamp = int(timestamp)
    now_ms = int((now or datetime.now(timezone.utc)).timestamp() * 1000)
    age = max(0, int((now_ms - timestamp) / 1000)) if timestamp else None
    change = _number(quote_row.get("change"))
    previous = price - change if change is not None else _number(row.get("previous_day_closing"))
    change_pct = _number(quote_row.get("change_pct"))
    if change_pct is None and previous and previous > 0:
        change_pct = (price - previous) / previous * 100

    market_status = str(row.get("curmktstatus") or row.get("mainmktstatus") or "").upper()
    real_time = str(row.get("realTime") or "").lower() == "true"
    if age is not None and age <= 1800:
        status = "live" if real_time and market_status in {"REG_MKT", "REGULAR"} else "indicative"
    elif age is not None and age <= 86400 and market_status in {"CLOSE", "POST_MKT", "CLOSED"}:
        status = "closed"
    else:
        status = "unavailable"
    return {
        "symbol": symbol, "ticker": spec["ticker"], "label": spec["label"], "unit": spec["unit"],
        "price": round(price, 4), "previous_close": round(previous, 4) if previous is not None else None,
        "change_pct": round(change_pct, 3) if change_pct is not None else None,
        "timestamp": timestamp, "quoteAgeSeconds": age,
        "marketState": market_status or "UNKNOWN",
        "stale": status == "unavailable", "status": status,
        "source": "CNBC public quote API (extended)" if quote_row is extended else "CNBC public quote API",
        "source_url": f"https://www.cnbc.com/quotes/{quote(spec['ticker'], safe='')}",
    }


async def _fetch_cnbc_quick_quote(session, symbol, spec):
    params = {
        "symbols": spec["ticker"],
        "requestMethod": "quick",
        "noform": "1",
        "partnerId": "2",
        "fund": "1",
        "exthrs": "1",
        "output": "json",
    }
    async with session.get(CNBC_QUICK_URL, params=params, headers=HEADERS, timeout=TIMEOUT) as response:
        response.raise_for_status()
        payload = await response.json(content_type=None)
    return parse_cnbc_quick_quote(payload, symbol, spec)


def parse_yahoo_quote(payload, symbol, spec, now=None):
    chart = (payload or {}).get("chart") or {}
    if chart.get("error"):
        raise ValueError("Yahoo Finance chart API returned an error")
    results = chart.get("result") or []
    meta = results[0].get("meta") if results and isinstance(results[0], dict) else None
    if not isinstance(meta, dict):
        raise ValueError("Yahoo Finance chart response contained no metadata")
    scale = _number(spec.get("yahoo_scale")) or 1.0
    price = _number(meta.get("regularMarketPrice"))
    if price is None or price <= 0:
        raise ValueError("Yahoo Finance quote contained no valid price")
    price /= scale
    previous = _number(meta.get("previousClose"))
    if previous is not None:
        previous /= scale
    timestamp_s = _number(meta.get("regularMarketTime"))
    timestamp = int(timestamp_s * 1000) if timestamp_s else None
    now_ms = int((now or datetime.now(timezone.utc)).timestamp() * 1000)
    age = max(0, int((now_ms - timestamp) / 1000)) if timestamp else None
    market_state = str(meta.get("marketState") or "UNKNOWN").upper()
    status = _quote_status(age, market_state)
    change_pct = _number(meta.get("regularMarketChangePercent"))
    if change_pct is None and previous and previous > 0:
        change_pct = (price - previous) / previous * 100
    ticker = str(meta.get("symbol") or spec.get("fallback_ticker") or spec["ticker"])
    return {
        "symbol": symbol, "ticker": ticker, "label": spec["label"], "unit": spec["unit"],
        "price": round(price, 4), "previous_close": round(previous, 4) if previous is not None else None,
        "change_pct": round(change_pct, 3) if change_pct is not None else None,
        "timestamp": timestamp, "quoteAgeSeconds": age, "marketState": market_state,
        "stale": status == "unavailable", "status": status,
        "source": "Yahoo Finance public chart API",
        "source_url": f"https://finance.yahoo.com/quote/{quote(ticker, safe='')}",
    }


def parse_gold_api_quote(payload, now=None):
    price = _number((payload or {}).get("price"))
    timestamp = _utc_ms((payload or {}).get("updatedAt"))
    if price is None or price <= 0:
        raise ValueError("Gold-API response contained no valid XAU/USD price")
    now_ms = int((now or datetime.now(timezone.utc)).timestamp() * 1000)
    age = max(0, int((now_ms - timestamp) / 1000)) if timestamp else None
    status = "live" if age is not None and age <= 1800 else "unavailable"
    return {
        "symbol": "XAUUSD", "ticker": "XAU", "label": "Gold spot (XAU/USD)", "unit": "USD",
        "price": round(price, 4), "previous_close": None, "change_pct": None,
        "timestamp": timestamp, "quoteAgeSeconds": age, "marketState": "24H",
        "stale": status == "unavailable", "status": status,
        "source": "Gold-API public spot quote", "source_url": "https://gold-api.com/",
    }


async def _fetch_yahoo_quote(session, symbol, spec):
    ticker = spec.get("fallback_ticker") or spec["ticker"]
    url = YAHOO_BASE + quote(ticker, safe="")
    async with session.get(
        url, params={"range": "1d", "interval": "1m"},
        headers=YAHOO_HEADERS, timeout=TIMEOUT,
    ) as response:
        response.raise_for_status()
        payload = await response.json(content_type=None)
    return parse_yahoo_quote(payload, symbol, spec)


async def fetch_quote(session, symbol, spec):
    if spec["provider"] == "cnbc_quick":
        return await _fetch_cnbc_quick_quote(session, symbol, spec)
    if spec["provider"] == "yahoo":
        return await _fetch_yahoo_quote(session, symbol, spec)
    if spec["provider"] == "gold_api":
        async with session.get(GOLD_API_URL, headers=YAHOO_HEADERS, timeout=TIMEOUT) as response:
            response.raise_for_status()
            payload = await response.json(content_type=None)
        return parse_gold_api_quote(payload)

    try:
        if spec["provider"] == "nasdaq":
            url = NASDAQ_BASE + quote(spec["ticker"], safe="") + "/info"
            params = {"assetclass": spec.get("asset_class", "etf")}
            async with session.get(url, params=params, headers=HEADERS, timeout=TIMEOUT) as response:
                response.raise_for_status()
                payload = await response.json(content_type=None)
            result = parse_nasdaq_quote(payload, symbol, spec)
        else:
            params = {"symbols": spec["ticker"], "requestMethod": "quick", "noform": "1", "partnerId": "2", "fund": "1", "exthrs": "1"}
            async with session.get(CNBC_URL, params=params, headers=HEADERS, timeout=TIMEOUT) as response:
                response.raise_for_status()
                payload = await response.json(content_type=None)
            result = parse_cnbc_quote(payload, symbol, spec)
        if result["status"] == "unavailable":
            raise ValueError("primary quote was stale or had no timestamp")
        result["fallback_used"] = False
        return result
    except asyncio.CancelledError:
        raise
    except Exception as primary_error:
        fallback = spec.get("fallback")
        if fallback == "cnbc_quick":
            result = await _fetch_cnbc_quick_quote(session, symbol, spec)
        elif fallback == "yahoo":
            result = await _fetch_yahoo_quote(session, symbol, spec)
        else:
            raise
        result["fallback_used"] = True
        result["primary_provider"] = spec["provider"]
        result["primary_error_type"] = type(primary_error).__name__
        return result


async def market_context_stream(session, hub, interval_seconds=INTERVAL_SECONDS):
    """Poll independent public quote sources serially to respect free-provider limits."""
    interval = max(60, int(interval_seconds))
    failures = {symbol: 0 for symbol in SYMBOLS}
    while True:
        started = time.perf_counter()
        status = {}
        for symbol, spec in SYMBOLS.items():
            try:
                result = await fetch_quote(session, symbol, spec)
                if result.get("status") not in VALID_QUOTE_STATES:
                    raise ValueError("quote is stale or unavailable")
                failures[symbol] = 0
                status[symbol] = {
                    "status": result["status"],
                    "last_success": datetime.now(timezone.utc).isoformat(),
                    "source_timestamp": result["timestamp"],
                    "quote_age_seconds": result["quoteAgeSeconds"],
                    "market_state": result["marketState"],
                    "provider": result["source"],
                    "fallback_used": bool(result.get("fallback_used", False)),
                    "primary_error_type": result.get("primary_error_type"),
                    "consecutive_failures": 0,
                }
                await hub.publish("ticker", result)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                failures[symbol] += 1
                status[symbol] = {
                    "status": "error",
                    "last_error": str(exc)[:180],
                    "consecutive_failures": failures[symbol],
                    "provider": spec["provider"],
                    "fallback_provider": spec.get("fallback"),
                }
                log.warning("Cross-asset quote %s failed: %s", symbol, str(exc)[:180])
            await asyncio.sleep(1)
        healthy = sum(item.get("status") in VALID_QUOTE_STATES for item in status.values())
        hub.market_context_health = {
            "provider": "Nasdaq/CNBC primary; CNBC quick-quote fallback; Gold-API XAU/USD spot",
            "state": "connected" if healthy == len(SYMBOLS) else "degraded",
            "interval_seconds": interval,
            "last_checked": datetime.now(timezone.utc).isoformat(),
            "last_cycle_ms": round((time.perf_counter() - started) * 1000, 2),
            "symbols": status,
            "coverage_note": "UUP is a USD ETF proxy, GLD is a gold ETF proxy, @GC.1 is the COMEX front-month gold future, XAUUSD is an indicative spot quote, SPY/QQQ are equity ETFs, and US10Y is a Treasury yield quote. Public indicative quotes are not execution prices.",
        }
        await asyncio.sleep(interval)
