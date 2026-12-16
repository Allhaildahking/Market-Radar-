#!/usr/bin/env python3
"""Compare live Market Radar quotes and calendar health with public benchmarks."""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API_BASE = os.getenv("MARKET_RADAR_API_BASE", "https://market-radar-api-240q.onrender.com").rstrip("/")
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36"
MAX_API_ATTEMPTS = 6


def fetch_json(url: str, timeout: int = 20):
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json,text/plain,*/*"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = response.read()
        return json.loads(body.decode("utf-8"))


def fetch_api(path: str):
    last_error = None
    for attempt in range(MAX_API_ATTEMPTS):
        try:
            return fetch_json(API_BASE + path)
        except Exception as exc:
            last_error = exc
            if attempt + 1 < MAX_API_ATTEMPTS:
                time.sleep(min(10, 3 + attempt * 2))
    raise RuntimeError(f"Market Radar endpoint unavailable: {path}: {type(last_error).__name__}")


def yahoo_quote(symbol: str):
    url = "https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(symbol, safe="")
    payload = fetch_json(url + "?range=1d&interval=1m")
    result = (payload.get("chart") or {}).get("result") or []
    if not result:
        raise ValueError(f"Yahoo returned no quote for {symbol}")
    meta = result[0].get("meta") or {}
    price = float(meta.get("regularMarketPrice") or 0)
    timestamp = int(meta.get("regularMarketTime") or 0)
    if price <= 0 or timestamp <= 0:
        raise ValueError(f"Yahoo quote invalid for {symbol}")
    return {
        "symbol": symbol,
        "price": price,
        "timestamp": timestamp,
        "market_state": meta.get("marketState", "UNKNOWN"),
    }


def coinbase_btc_quote():
    payload = fetch_json("https://api.exchange.coinbase.com/products/BTC-USD/ticker")
    price = float(payload.get("price") or 0)
    timestamp_text = str(payload.get("time") or "")
    timestamp = datetime.fromisoformat(timestamp_text.replace("Z", "+00:00")).timestamp()
    if price <= 0 or timestamp <= 0:
        raise ValueError("Coinbase BTC/USD quote invalid")
    return {"symbol": "BTC-USD", "price": price, "timestamp": timestamp}


def compare_prices(label, left, right, tolerance_pct, max_skew_seconds):
    if not left or not right:
        return {"label": label, "status": "missing"}
    a = float(left.get("price") or 0)
    b = float(right.get("price") or 0)
    ta = float(left.get("timestamp") or 0)
    tb = float(right.get("timestamp") or 0)
    if a <= 0 or b <= 0 or ta <= 0 or tb <= 0:
        return {"label": label, "status": "invalid"}
    skew = abs(ta - tb)
    if skew > max_skew_seconds:
        return {"label": label, "status": "unsynchronized", "timestamp_skew_seconds": round(skew, 1)}
    deviation = abs(a - b) / ((a + b) / 2) * 100
    return {
        "label": label,
        "status": "pass" if deviation <= tolerance_pct else "divergent",
        "market_radar_price": a,
        "benchmark_price": b,
        "deviation_pct": round(deviation, 4),
        "timestamp_skew_seconds": round(skew, 1),
        "tolerance_pct": tolerance_pct,
    }


def main():
    now = datetime.now(timezone.utc)
    report = {
        "checked_at": now.isoformat(),
        "api_base": API_BASE,
        "checks": {},
        "warnings": [],
        "failures": [],
    }

    health = fetch_api("/health")
    market = fetch_api("/api/market-state")
    calendar = fetch_api("/api/calendar")
    report["health"] = {
        "status": health.get("status"),
        "uptime_seconds": health.get("uptime_seconds"),
        "degraded_components": health.get("degraded_components", []),
    }
    if health.get("status") != "ok":
        report["warnings"].append(f"API health is {health.get('status')}; inspect /health for component details")

    tickers = market.get("tickers") or {}
    btc = tickers.get("BTCUSDT")
    coinbase_btc = coinbase_btc_quote()
    btc_reference = {
        "price": (btc or {}).get("price"),
        "timestamp": (btc or {}).get("timestamp", 0) / 1000,
    }
    btc_check = compare_prices(
        "BTCUSDT Binance vs Coinbase BTC-USD",
        btc_reference,
        coinbase_btc,
        tolerance_pct=0.5,
        max_skew_seconds=180,
    )
    report["checks"]["btc"] = btc_check
    if btc_check["status"] in {"divergent", "missing", "invalid", "unsynchronized"}:
        report["failures"].append("BTC independent price check did not pass")

    # Compare Yahoo with the primary Nasdaq/CNBC source when Market Radar has
    # one. When Yahoo is itself the fallback, explicitly report single-source
    # coverage rather than claiming independent validation.
    yahoo_symbols = {
        "SPY": ("SPY", 0.5),
        "QQQ": ("QQQ", 0.5),
        "USD_PROXY": ("UUP", 0.5),
        "GOLD_ETF": ("GLD", 0.5),
        "US10Y": ("^TNX", None),
    }
    cross_asset = {}
    for radar_symbol, (benchmark_symbol, tolerance) in yahoo_symbols.items():
        radar_quote = tickers.get(radar_symbol)
        if not radar_quote:
            cross_asset[radar_symbol] = {"status": "missing"}
            report["warnings"].append(f"Missing Market Radar quote: {radar_symbol}")
            continue
        provider = str(radar_quote.get("source") or "")
        if "Yahoo Finance" in provider:
            cross_asset[radar_symbol] = {"status": "single_provider", "provider": provider}
            continue
        try:
            benchmark = yahoo_quote(benchmark_symbol)
        except Exception as exc:
            cross_asset[radar_symbol] = {
                "status": "benchmark_unavailable",
                "provider": "Yahoo Finance",
                "error_type": type(exc).__name__,
            }
            report["warnings"].append(f"Independent Yahoo benchmark unavailable for {radar_symbol}")
            continue
        if radar_quote.get("status") == "closed" or str(benchmark.get("marketState") or "").upper() in {"CLOSED", "CLOSE"}:
            cross_asset[radar_symbol] = {"status": "market_closed", "provider": "Yahoo Finance"}
            report["warnings"].append(f"Independent {radar_symbol} comparison skipped while its market is closed")
            continue
        if radar_symbol == "US10Y":
            left = {"price": radar_quote.get("price"), "timestamp": (radar_quote.get("timestamp") or 0) / 1000}
            right = benchmark
            diff = abs(float(left["price"]) - float(right["price"]))
            skew = abs(float(left["timestamp"]) - float(right["timestamp"]))
            cross_asset[radar_symbol] = {
                "status": "unsynchronized" if skew > 1800 else "pass" if diff <= 0.03 else "divergent",
                "market_radar_yield_pct": left["price"],
                "yahoo_tnx_yield_pct": right["price"],
                "absolute_difference_pct_points": round(diff, 4),
                "timestamp_skew_seconds": round(skew, 1),
            }
        else:
            left = {
                "price": radar_quote.get("price"),
                "timestamp": (radar_quote.get("timestamp") or 0) / 1000,
            }
            cross_asset[radar_symbol] = compare_prices(
                f"{radar_symbol} primary provider vs Yahoo {benchmark_symbol}",
                left,
                benchmark,
                tolerance_pct=tolerance,
                max_skew_seconds=1800,
            )
        if cross_asset[radar_symbol]["status"] == "divergent":
            report["failures"].append(f"Cross-provider divergence: {radar_symbol}")
    report["checks"]["cross_asset"] = cross_asset

    xau = tickers.get("XAUUSD")
    gold_futures = tickers.get("GOLD_FUTURES")
    if xau and gold_futures:
        if xau.get("status") in {"closed", "stale", "unavailable"} or gold_futures.get("status") in {"closed", "stale", "unavailable"}:
            report["checks"]["gold_proxy"] = {"status": "market_closed_or_quote_stale"}
            report["warnings"].append("Spot gold/front-month futures comparison skipped while a quote is closed or stale")
        else:
            # Spot XAU and the CNBC front-month COMEX future are different
            # instruments; this is a broad sanity check, not exact price parity.
            report["checks"]["gold_proxy"] = compare_prices(
                "Gold-API XAU/USD spot vs CNBC COMEX front-month future",
                {"price": xau.get("price"), "timestamp": (xau.get("timestamp") or 0) / 1000},
                {"price": gold_futures.get("price"), "timestamp": (gold_futures.get("timestamp") or 0) / 1000},
                tolerance_pct=2.0,
                max_skew_seconds=900,
            )
    else:
        report["checks"]["gold_proxy"] = {"status": "missing_proxy"}
        report["warnings"].append("Spot gold/front-month futures comparison unavailable")

    events = calendar.get("events") or []
    sources = calendar.get("sources") or {}
    now_ms = int(now.timestamp() * 1000)
    def event_timestamp_ms(event):
        raw = event.get("timestamp")
        try:
            numeric = float(raw)
            return int(numeric if numeric > 10**12 else numeric * 1000)
        except (TypeError, ValueError, OverflowError):
            try:
                return int(datetime.fromisoformat(str(event.get("starts_at", "")).replace("Z", "+00:00")).timestamp() * 1000)
            except (TypeError, ValueError, OverflowError):
                return 0

    future = [event for event in events if event_timestamp_ms(event) >= now_ms]
    verified_future = [event for event in future if event.get("verified") is True and event.get("source_url")]
    source_checks = {}
    for name in ("BLS", "BEA", "FOMC", "Census"):
        source = sources.get(name) or {}
        last_success = source.get("last_success")
        try:
            age_hours = (now - datetime.fromisoformat(last_success.replace("Z", "+00:00"))).total_seconds() / 3600
        except Exception:
            age_hours = None
        source_checks[name] = {
            "status": source.get("status"),
            "events": source.get("events", 0),
            "age_hours": round(age_hours, 2) if age_hours is not None else None,
            "url": source.get("url"),
        }
        if source.get("status") == "fallback":
            report["warnings"].append(f"Economic calendar source is using its fallback: {name}")
        if source.get("status") not in {"ok", "fallback"} or not source.get("events") or age_hours is None or age_hours > 24:
            report["failures"].append(f"Economic calendar source unhealthy or stale: {name}")
    report["checks"]["calendar"] = {
        "status": calendar.get("status"),
        "total_events": len(events),
        "future_events": len(future),
        "verified_future_events": len(verified_future),
        "sources": source_checks,
    }
    if not future or not verified_future:
        report["failures"].append("No verified future economic-calendar events")

    # If the calendar feed has aged a past event out, validate the same
    # observation against the BLS source-health snapshot instead of inventing
    # a missing calendar row.
    release_needles = {
        "NFP": ("employment situation", "nonfarm payroll"),
        "CPI": ("consumer price index",),
        "PPI": ("producer price index",),
        "JOLTS": ("job openings",),
    }
    health_sources = health.get("sources") or {}
    employment_health = health_sources.get("BLS Employment Time Series") or {}
    principal_health = health_sources.get("US BLS Principal Economic Indicators") or {}
    principal_indicators = principal_health.get("indicators") or {}
    source_observations = {
        "NFP": {
            "status": employment_health.get("status"),
            "reference_month": employment_health.get("reference_month"),
            "has_values": employment_health.get("payroll_change") is not None
                and employment_health.get("unemployment_rate") is not None
                and employment_health.get("average_hourly_earnings_usd") is not None,
            "source": "BLS Employment Time Series",
        },
        "CPI": {
            "status": principal_health.get("status"),
            "reference_month": (principal_indicators.get("cpi") or {}).get("period"),
            "has_values": (principal_indicators.get("cpi") or {}).get("value") is not None,
            "source": "US BLS Principal Economic Indicators",
        },
        "PPI": {
            "status": principal_health.get("status"),
            "reference_month": (principal_indicators.get("ppi") or {}).get("period"),
            "has_values": (principal_indicators.get("ppi") or {}).get("value") is not None,
            "source": "US BLS Principal Economic Indicators",
        },
        "JOLTS": {
            "status": principal_health.get("status"),
            "reference_month": (principal_indicators.get("jolts_openings") or {}).get("period"),
            "has_values": (principal_indicators.get("jolts_openings") or {}).get("value") is not None,
            "source": "US BLS Principal Economic Indicators",
        },
    }
    bls_release_checks = {}
    for category, needles in release_needles.items():
        candidates = [
            event for event in events
            if any(term in str(event.get("title") or "").lower() for term in needles)
            and ("labor statistics" in str(event.get("source") or "").lower()
                 or "bls" in str(event.get("source") or "").lower())
            and 0 < now_ms - event_timestamp_ms(event) <= 45 * 86400 * 1000
        ]
        latest = max(candidates, key=event_timestamp_ms) if candidates else None
        has_actual = bool(latest and isinstance(latest.get("actual"), dict) and latest.get("actual"))
        source_observation = source_observations[category]
        source_valid = source_observation["status"] == "ok" and source_observation["has_values"]
        if latest:
            validation_status = "calendar_actuals" if has_actual else "calendar_actuals_missing"
            if not has_actual:
                report["failures"].append(f"Recent BLS {category} calendar event has no attached actual values")
        else:
            validation_status = "source_health_only" if source_valid else "source_health_missing"
            if source_valid:
                report["warnings"].append(
                    f"No recent BLS {category} calendar row; validated from the official-series health snapshot"
                )
            else:
                report["failures"].append(f"No recent BLS {category} event or valid BLS series observation")
        bls_release_checks[category] = {
            "validation": validation_status,
            "event_title": latest.get("title") if latest else None,
            "scheduled_at": latest.get("starts_at") if latest else None,
            "has_calendar_actual": has_actual,
            "source_health": source_observation,
            "release_status": latest.get("release_status") if latest else None,
            "release_source": latest.get("release_source") if latest else None,
        }
    report["checks"]["bls_release_actuals"] = bls_release_checks

    report["status"] = "failed" if report["failures"] else "passed"
    output = Path(os.getenv("VALIDATION_OUTPUT", "validation_report.json"))
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 1 if report["failures"] else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(json.dumps({
            "status": "failed",
            "error_type": type(exc).__name__,
            "error": str(exc)[:300],
        }, indent=2))
        sys.exit(1)
