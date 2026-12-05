"""Secondary FRED CSV fallback for BLS employment data when BLS is unreachable.

This is a BLS-derived secondary data path, not an official BLS release feed.
It deliberately does not invent a publication timestamp or market consensus.
"""
import asyncio
import csv
import hashlib
import io
import os
import time
from datetime import datetime, timedelta, timezone

import aiohttp

from .cross_source import publish_source_event


FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv"
PAYEMS_URL = "https://fred.stlouisfed.org/series/PAYEMS"
UNRATE_URL = "https://fred.stlouisfed.org/series/UNRATE"


def _observations(body, series):
    rows = []
    for row in csv.DictReader(io.StringIO(body or "")):
        raw_date = (row.get("observation_date") or "").strip()
        raw_value = (row.get(series) or "").strip()
        if not raw_date or not raw_value or raw_value == ".":
            continue
        try:
            rows.append((datetime.strptime(raw_date, "%Y-%m-%d").date(), float(raw_value)))
        except (TypeError, ValueError):
            continue
    return sorted(rows)


def build_nfp_snapshot(payems_csv, unrate_csv, detected_at=None, max_age_days=75):
    """Build one current monthly NFP snapshot from FRED's PAYEMS and UNRATE series."""
    now = detected_at or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    payrolls = _observations(payems_csv, "PAYEMS")
    unemployment = _observations(unrate_csv, "UNRATE")
    if len(payrolls) < 2 or not unemployment:
        return None

    period, current_level = payrolls[-1]
    previous_period, previous_level = payrolls[-2]
    if period <= previous_period or (now.date() - period).days > max_age_days:
        return None
    matching_rates = [(day, value) for day, value in unemployment if day <= period]
    if not matching_rates:
        return None

    payroll_change = int(round((current_level - previous_level) * 1000))
    unemployment_rate = matching_rates[-1][1]
    reference_month = period.strftime("%B %Y")
    signed_jobs = f"{payroll_change:+,}"
    title = (f"US jobs data (FRED): payroll employment {signed_jobs}; "
             f"unemployment {unemployment_rate:.1f}% ({reference_month})")
    summary = (
        f"FRED's latest PAYEMS observation for {reference_month} changed by {signed_jobs} "
        f"jobs from {previous_period.strftime('%B %Y')}; the latest unemployment rate "
        f"for that period is {unemployment_rate:.1f}%. These are BLS-derived FRED series, "
        "not a direct BLS release feed. Values may be revised; no market consensus is supplied."
    )
    published = now.astimezone(timezone.utc).isoformat()
    identity = f"FRED-PAYEMS|{period.isoformat()}|{payroll_change}|{unemployment_rate:.3f}"
    item_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return {
        "id": item_id,
        "source": "FRED (BLS-derived)",
        "title": title,
        "summary": summary,
        "link": PAYEMS_URL,
        "source_url": FRED_CSV,
        "published": published,
        "source_published_at": None,
        "detected": published,
        "category": "Macro",
        "feed_category": "economic_data",
        "level": "HIGH",
        "impact": "HIGH",
        "score": 8,
        "assets": ["USD / DXY", "GOLD / XAUUSD", "FOREX", "EQUITIES"],
        "bias": "NEUTRAL",
        "reason": "Secondary monthly employment snapshot from FRED PAYEMS and UNRATE series",
        "event_type": "macro_release_snapshot",
        "data_period": period.strftime("%Y-%m"),
        "source_fallback": "fred_public_csv_secondary",
        "verification_status": "SECONDARY_FRED_SERIES_BLS_DERIVED",
        "release_metrics": {
            "indicator": "NFP",
            "source": "Federal Reserve Bank of St. Louis (FRED), BLS-derived series",
            "source_url": PAYEMS_URL,
            "status": "actuals_from_fred_series",
            "reference_month": reference_month,
            "nonfarm_payroll_change": payroll_change,
            "unemployment_rate_percent": unemployment_rate,
            "average_hourly_earnings_usd": None,
            "revisions": [],
            "forecast": None,
            "forecast_status": "not_available_from_fred_series",
        },
    }


async def _fetch_series(session, series, start_date, timeout):
    url = f"{FRED_CSV}?id={series}&cosd={start_date.isoformat()}"
    headers = {"User-Agent": "MarketRadar/0.1 (public macro data fallback)",
               "Accept": "text/csv"}
    async with session.get(url, headers=headers, timeout=timeout) as response:
        response.raise_for_status()
        return await response.text()


async def run_fred_macro_fallback(session, store, hub, collector):
    """Poll FRED every five minutes only while the primary BLS employment feed is unhealthy."""
    interval = max(300, int(os.getenv("FRED_FALLBACK_INTERVAL_SECONDS", "300")))
    timeout = aiohttp.ClientTimeout(total=15)
    await asyncio.sleep(20)  # Let the first BLS collection pass establish source health.
    while True:
        bls_health = collector.source_health.get("US BLS Employment Situation", {})
        if bls_health.get("status") != "ok":
            started = time.perf_counter()
            try:
                start_date = (datetime.now(timezone.utc).date() - timedelta(days=120)).replace(day=1)
                payems_csv, unrate_csv = await asyncio.gather(
                    _fetch_series(session, "PAYEMS", start_date, timeout),
                    _fetch_series(session, "UNRATE", start_date, timeout),
                )
                item = build_nfp_snapshot(payems_csv, unrate_csv)
                if item is None:
                    raise ValueError("FRED returned no recent paired PAYEMS/UNRATE observations")
                if not store.has_seen(item["id"]):
                    await publish_source_event(item, store, hub)
                collector._set_source_health(
                    "FRED Macro CSV", "ok",
                    last_success=datetime.now(timezone.utc).isoformat(),
                    last_ms=round((time.perf_counter() - started) * 1000, 2),
                    data_period=item["data_period"],
                    last_error=None,
                    transport="FRED public CSV (secondary BLS-derived data)",
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                collector._set_source_health(
                    "FRED Macro CSV", "error",
                    last_error=(str(exc).strip() or type(exc).__name__)[:180],
                    last_ms=round((time.perf_counter() - started) * 1000, 2),
                )
        await asyncio.sleep(interval)
