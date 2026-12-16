"""Official BLS Public Data API v1 fallback for employment release actuals.

Version 1.0 is public and does not require a registration key. Its unregistered
quota is 25 requests/day, so this worker checks every four hours (3 requests
per check) and stops querying once the calendar event has actuals.
"""
import asyncio
import logging
import math
import re
from datetime import datetime, timedelta, timezone

import aiohttp

from market_radar.calendar import attach_release_metrics_to_calendar
from market_radar.config import USER_AGENT

log = logging.getLogger("market_radar.bls_release")
BLS_API_URL = "https://api.bls.gov/publicAPI/v1/timeseries/data/"
BLS_API_DOCS = "https://www.bls.gov/developers/"
BLS_EMPLOYMENT_URL = "https://www.bls.gov/news.release/empsit.nr0.htm"
SERIES = {
    "payrolls": "CES0000000001",
    "unemployment": "LNS14000000",
    "earnings": "CES0500000003",
}


def reference_month_from_title(title):
    match = re.search(r"([A-Za-z]+\s+\d{4})", str(title or ""))
    if not match:
        return None
    try:
        return datetime.strptime(match.group(1), "%B %Y").strftime("%B %Y")
    except ValueError:
        return None


def extract_series_observations(payload, series_id):
    results = payload.get("Results") or {}
    if isinstance(results, list):
        results = results[0] if results else {}
    series_rows = results.get("series") or []
    for series in series_rows:
        if series.get("seriesID") != series_id:
            continue
        observations = {}
        for row in series.get("data") or []:
            year = str(row.get("year") or "")
            period = str(row.get("period") or "")
            raw = row.get("value")
            try:
                value = float(raw)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(value):
                continue
            footnotes = row.get("footnotes") or []
            preliminary = any(str(note.get("code") or "").upper() == "P" for note in footnotes)
            observations[(year, period)] = {"value": value, "preliminary": preliminary}
        return observations
    return {}


def build_employment_metrics(reference_month, payrolls, unemployment, earnings):
    try:
        month = datetime.strptime(reference_month, "%B %Y").replace(day=1)
    except (TypeError, ValueError):
        return None
    previous_month = (month - timedelta(days=1)).replace(day=1)
    current_key = (str(month.year), f"M{month.month:02d}")
    previous_key = (str(previous_month.year), f"M{previous_month.month:02d}")
    payroll_current = payrolls.get(current_key)
    payroll_previous = payrolls.get(previous_key)
    unemployment_value = unemployment.get(current_key)
    earnings_value = earnings.get(current_key)
    required = (payroll_current, payroll_previous, unemployment_value, earnings_value)
    if any(value is None for value in required):
        return None
    values = [float(value["value"]) for value in required]
    if any(not math.isfinite(value) for value in values):
        return None
    if not 0 <= values[2] <= 100 or values[3] <= 0:
        return None

    preliminary = any(bool(value.get("preliminary")) for value in required)
    vintage = "preliminary" if preliminary else "latest"
    return {
        "indicator": "NFP",
        "status": "actuals_from_bls_public_api_" + vintage,
        "source": "U.S. Bureau of Labor Statistics (Public Data API v1 · " + vintage + ")",
        "source_url": BLS_API_DOCS,
        "reference_month": month.strftime("%B %Y"),
        "nonfarm_payroll_change": int(round((values[0] - values[1]) * 1000)),
        "unemployment_rate_percent": round(values[2], 1),
        "average_hourly_earnings_usd": round(values[3], 2),
        "forecast": None,
        "previous": None,
        "revisions": [],
        "data_vintage": vintage,
        "series_ids": SERIES.copy(),
    }


async def _fetch_series_batch(session, series_ids):
    """Fetch related BLS series in one documented v1 POST request."""
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json", "Content-Type": "application/json"}
    timeout = aiohttp.ClientTimeout(total=18)
    async with session.post(BLS_API_URL, headers=headers, json={"seriesid": list(series_ids)}, timeout=timeout) as response:
        response.raise_for_status()
        payload = await response.json(content_type=None)
    if not isinstance(payload, dict) or payload.get("status") != "REQUEST_SUCCEEDED":
        messages = payload.get("message", []) if isinstance(payload, dict) else []
        raise RuntimeError("BLS API request failed for " + ",".join(series_ids) + ": " + "; ".join(str(message) for message in messages)[:300])
    return {series_id: extract_series_observations(payload, series_id) for series_id in series_ids}


async def _fetch_series(session, series_id):
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    timeout = aiohttp.ClientTimeout(total=12)
    async with session.get(BLS_API_URL + series_id, headers=headers, timeout=timeout) as response:
        response.raise_for_status()
        payload = await response.json(content_type=None)
    if payload.get("status") != "REQUEST_SUCCEEDED":
        raise RuntimeError("BLS API did not return REQUEST_SUCCEEDED for " + series_id)
    return extract_series_observations(payload, series_id)


async def bls_employment_release_worker(session, hub, store=None, interval_seconds=14400):
    """Attach official BLS series actuals when the HTML/RSS release paths are blocked."""
    await asyncio.sleep(60)  # allow the initial calendar fetch to populate the hub
    log.info("BLS Public Data API employment fallback started; interval=%ss", interval_seconds)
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
                reference_month = reference_month_from_title(title)
                if not reference_month:
                    # Official BLS calendar feeds often publish only the release
                    # title. The Employment Situation released in a month refers
                    # to the preceding month.
                    reference_month = (scheduled.replace(day=1) - timedelta(days=1)).strftime("%B %Y")
                log.info("Checking official BLS API series for %s", reference_month)
                series_data = await _fetch_series_batch(session, SERIES.values())
                metrics = build_employment_metrics(
                    reference_month,
                    series_data[SERIES["payrolls"]],
                    series_data[SERIES["unemployment"]],
                    series_data[SERIES["earnings"]],
                )
                if not metrics:
                    log.warning("BLS API series are incomplete for %s; no actuals attached", reference_month)
                    continue
                release = {
                    "id": "bls-nfp-" + datetime.strptime(reference_month, "%B %Y").strftime("%Y-%m"),
                    "title": "The Employment Situation - " + reference_month,
                    "summary": (
                        "Employment actuals from the official BLS Public Data API v1. "
                        "Values are labelled as preliminary/latest series data, not a preserved first-release vintage."
                    ),
                    "source": metrics["source"],
                    "source_url": BLS_API_DOCS,
                    "link": BLS_EMPLOYMENT_URL,
                    "published": scheduled.isoformat(),
                    "timestamp_type": "scheduled_release_time",
                    "release_metrics": metrics,
                }
                attached = await attach_release_metrics_to_calendar(hub, release, store)
                if attached:
                    log.info(
                        "Attached official BLS employment actuals to %d calendar event(s): %s; payroll=%s; unemployment=%.1f%%; AHE=$%.2f; vintage=%s",
                        attached, reference_month, metrics["nonfarm_payroll_change"],
                        metrics["unemployment_rate_percent"], metrics["average_hourly_earnings_usd"],
                        metrics["data_vintage"],
                    )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("BLS employment release refresh failed: %s: %r", type(exc).__name__, exc)
        await asyncio.sleep(max(3600, int(interval_seconds)))


def _scheduled_datetime(value):
    try:
        parsed = datetime.fromisoformat(str(value or "").replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
