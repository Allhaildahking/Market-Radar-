"""FRED-backed fallback for attaching BLS employment actuals to calendar events.

FRED republishes the underlying BLS series. Values are labelled as the latest
revised vintage, not represented as a verbatim first-release BLS table.
"""
import asyncio
import csv
import io
import logging
import math
import re
from datetime import datetime, timedelta, timezone

import aiohttp

from market_radar.calendar import attach_release_metrics_to_calendar
from market_radar.config import USER_AGENT

log = logging.getLogger("market_radar.fred_release")
FRED_GRAPH_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"
BLS_EMPLOYMENT_URL = "https://www.bls.gov/news.release/empsit.nr0.htm"
SERIES_URL = "https://fred.stlouisfed.org/series/PAYEMS"


def parse_fred_csv(text, series_id):
    """Return {YYYY-MM-01: float} observations from FRED's public CSV endpoint."""
    values = {}
    reader = csv.DictReader(io.StringIO(str(text or "").lstrip("\ufeff")))
    for row in reader:
        date = str(row.get("observation_date") or row.get("DATE") or "").strip()
        raw = row.get(series_id) or row.get(series_id.lower()) or row.get("value")
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue
        if date and math.isfinite(value):
            values[date] = value
    return values


def build_employment_metrics(reference_month, payrolls, unemployment, earnings):
    """Build transparent latest-vintage NFP metrics from the three BLS series."""
    try:
        month = datetime.strptime(reference_month, "%B %Y").replace(day=1)
    except (TypeError, ValueError):
        return None
    previous_month = (month - timedelta(days=1)).replace(day=1)
    current_key = month.strftime("%Y-%m-%d")
    previous_key = previous_month.strftime("%Y-%m-%d")
    payroll_current = payrolls.get(current_key)
    payroll_previous = payrolls.get(previous_key)
    unemployment_value = unemployment.get(current_key)
    earnings_value = earnings.get(current_key)
    values = (payroll_current, payroll_previous, unemployment_value, earnings_value)
    if any(value is None or not math.isfinite(float(value)) for value in values):
        return None
    if not 0 <= float(unemployment_value) <= 100 or float(earnings_value) <= 0:
        return None

    payroll_change = int(round((float(payroll_current) - float(payroll_previous)) * 1000))
    return {
        "indicator": "NFP",
        "status": "actuals_from_fred_series_latest_vintage",
        "source": "FRED (BLS series mirror · latest revised values)",
        "source_url": SERIES_URL,
        "reference_month": month.strftime("%B %Y"),
        "nonfarm_payroll_change": payroll_change,
        "unemployment_rate_percent": round(float(unemployment_value), 1),
        "average_hourly_earnings_usd": round(float(earnings_value), 2),
        "forecast": None,
        "previous": None,
        "revisions": [],
        "data_vintage": "latest_revised",
        "series_ids": {
            "nonfarm_payrolls": "PAYEMS",
            "unemployment_rate": "UNRATE",
            "average_hourly_earnings": "CES0500000003",
        },
    }


def _reference_month_from_title(title):
    match = re.search(r"([A-Za-z]+\s+\d{4})", str(title or ""))
    if not match:
        return None
    try:
        return datetime.strptime(match.group(1), "%B %Y").strftime("%B %Y")
    except ValueError:
        return None


def _scheduled_datetime(value):
    try:
        parsed = datetime.fromisoformat(str(value or "").replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


async def _fetch_series(session, series_id, start_date, end_date):
    headers = {"User-Agent": USER_AGENT, "Accept": "text/csv"}
    params = {"id": series_id, "cosd": start_date, "coed": end_date}
    timeout = aiohttp.ClientTimeout(total=12)
    async with session.get(FRED_GRAPH_URL, params=params, headers=headers, timeout=timeout) as response:
        response.raise_for_status()
        body = await response.text()
    return parse_fred_csv(body, series_id)


async def fred_employment_release_worker(session, hub, store=None, interval_seconds=900):
    """Attach FRED-mirrored BLS employment actuals when BLS blocks the host."""
    await asyncio.sleep(60)  # allow the initial calendar fetch to populate the hub
    log.info("FRED BLS employment fallback started; interval=%ss", interval_seconds)
    while True:
        try:
            now = datetime.now(timezone.utc)
            events = tuple(getattr(hub, "calendar_events", {}).values())
            for event in events:
                title = str(event.get("title") or "")
                if "employment situation" not in title.lower() and "nonfarm payroll" not in title.lower():
                    continue
                actual = event.get("actual")
                has_actuals = isinstance(actual, dict) and any(value is not None for value in actual.values())
                if isinstance(event.get("release_metrics"), dict) or has_actuals:
                    continue
                scheduled = _scheduled_datetime(event.get("starts_at"))
                if scheduled is None or scheduled > now or now - scheduled > timedelta(days=14):
                    continue
                reference_month = _reference_month_from_title(title)
                if not reference_month:
                    continue
                log.info("Checking FRED BLS series for %s", reference_month)
                month = datetime.strptime(reference_month, "%B %Y").replace(day=1)
                previous_month = (month - timedelta(days=1)).replace(day=1)
                start_date = previous_month.strftime("%Y-%m-%d")
                month_date = month.strftime("%Y-%m-%d")
                payrolls, unemployment, earnings = await asyncio.gather(
                    _fetch_series(session, "PAYEMS", start_date, month_date),
                    _fetch_series(session, "UNRATE", month_date, month_date),
                    _fetch_series(session, "CES0500000003", month_date, month_date),
                )
                metrics = build_employment_metrics(reference_month, payrolls, unemployment, earnings)
                if not metrics:
                    log.warning("FRED BLS series are incomplete for %s; no actuals attached", reference_month)
                    continue
                release = {
                    "id": "fred-nfp-" + month.strftime("%Y-%m"),
                    "title": "The Employment Situation - " + reference_month,
                    "summary": (
                        "BLS employment figures mirrored through FRED. "
                        "These are the latest revised series values, not a preserved first-release vintage."
                    ),
                    "source": metrics["source"],
                    "source_url": SERIES_URL,
                    "link": BLS_EMPLOYMENT_URL,
                    "published": scheduled.isoformat(),
                    "timestamp_type": "scheduled_release_time",
                    "release_metrics": metrics,
                }
                attached = await attach_release_metrics_to_calendar(hub, release, store)
                if attached:
                    log.info(
                        "Attached FRED employment actuals to %d calendar event(s): %s; payroll=%s; unemployment=%.1f%%; AHE=$%.2f",
                        attached, reference_month, metrics["nonfarm_payroll_change"],
                        metrics["unemployment_rate_percent"], metrics["average_hourly_earnings_usd"],
                    )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("FRED employment release refresh failed: %s", str(exc)[:220])
        await asyncio.sleep(max(60, int(interval_seconds)))
