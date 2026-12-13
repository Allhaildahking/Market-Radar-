"""Keyless official BLS time-series fallback with a FRED CSV backup.

The public BLS time-series pages are preferred because they are reachable without
an API key or daily API quota. FRED's public graph CSV export remains secondary.
Neither source is treated as a preserved first-release BLS vintage.
"""
import asyncio
import csv
import io
import html
import re
import logging
import os
import time
from datetime import datetime, timedelta, timezone

import aiohttp

log = logging.getLogger("market_radar.fred_csv")
FRED_CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=PAYEMS,UNRATE"


def parse_fred_employment_csv(body, now=None, max_age_days=75):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    rows = {}
    for row in csv.DictReader(io.StringIO(body or "")):
        date_text = row.get("observation_date") or row.get("DATE")
        payroll_text = row.get("PAYEMS")
        rate_text = row.get("UNRATE")
        if not date_text:
            continue
        try:
            period = datetime.strptime(date_text, "%Y-%m-%d")
            payroll = float(payroll_text) if payroll_text not in (None, "", ".") else None
            rate = float(rate_text) if rate_text not in (None, "", ".") else None
        except (TypeError, ValueError):
            continue
        rows[period.strftime("%Y-%m")] = {"date": period, "payroll": payroll, "rate": rate}
    periods = sorted(key for key, value in rows.items() if value["payroll"] is not None and value["rate"] is not None)
    if len(periods) < 2:
        return None
    current_key = periods[-1]
    current = rows[current_key]
    previous_date = current["date"].replace(day=1)
    previous_month = (previous_date.replace(day=1) - __import__("datetime").timedelta(days=1)).strftime("%Y-%m")
    previous = rows.get(previous_month)
    if not previous or previous["payroll"] is None:
        return None
    if (now.date() - current["date"].date()).days > max_age_days:
        return None
    payroll_change = int(round((current["payroll"] - previous["payroll"]) * 1000))
    if not 0 <= current["rate"] <= 100:
        return None
    return {
        "data_period": current_key,
        "reference_month": current["date"].strftime("%B %Y"),
        "nonfarm_payroll_change": payroll_change,
        "unemployment_rate_percent": round(current["rate"], 1),
        "average_hourly_earnings_usd": None,
        "source": "Federal Reserve Economic Data (FRED)",
        "source_url": "https://fred.stlouisfed.org/graph/?g=PAYEMS,UNRATE",
        "status": "actuals_from_fred_latest_series",
        "timestamp_type": "server_detection_time",
    }


def parse_bls_timeseries_html(body):
    """Parse BLS public time-series annual rows into year/month observations."""
    observations = {}
    for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", body or "", flags=re.I | re.S):
        year_match = re.search(r"<th\b[^>]*>\s*(20\d{2})\s*</th>", row, flags=re.I | re.S)
        if not year_match:
            continue
        cells = re.findall(r"<td\b[^>]*>(.*?)</td>", row, flags=re.I | re.S)
        if len(cells) < 12:
            continue
        year = year_match.group(1)
        for month_number, cell in enumerate(cells[:12], start=1):
            value_text = html.unescape(re.sub(r"<[^>]+>", " ", cell)).replace(",", "").strip()
            if not value_text or value_text in {"-", "—"}:
                continue
            number_match = re.search(r"[-+]?\d+(?:\.\d+)?", value_text)
            if not number_match:
                continue
            try:
                value = float(number_match.group(0))
            except ValueError:
                continue
            observations[(year, f"M{month_number:02d}")] = {
                "value": value,
                "preliminary": bool(re.search(r"\(\s*P\s*\)", value_text, flags=re.I)),
            }
    return observations


def latest_bls_reference_month(series_data):
    """Find the newest month with payroll, unemployment, earnings and prior payroll data."""
    from .bls_release import SERIES

    payrolls = series_data.get(SERIES["payrolls"], {})
    unemployment = series_data.get(SERIES["unemployment"], {})
    earnings = series_data.get(SERIES["earnings"], {})
    candidates = []
    for year, period in payrolls:
        if not (period.startswith("M") and period[1:].isdigit() and 1 <= int(period[1:]) <= 12):
            continue
        key = (year, period)
        if key not in unemployment or key not in earnings:
            continue
        current = datetime(int(year), int(period[1:]), 1)
        previous = current - timedelta(days=1)
        previous_key = (str(previous.year), f"M{previous.month:02d}")
        if previous_key in payrolls:
            candidates.append(current)
    if not candidates:
        return None
    return max(candidates).strftime("%B %Y")


async def fetch_latest_bls_employment_metrics(session):
    """Fetch the three official BLS public time-series pages without an API key."""
    from .bls_release import SERIES, build_employment_metrics

    headers = {
        "User-Agent": "MarketRadar/1.0 (public BLS time-series data)",
        "Accept": "text/html,application/xhtml+xml",
    }
    timeout = aiohttp.ClientTimeout(total=25, connect=8, sock_read=20)

    async def fetch_series(series_id):
        url = f"https://data.bls.gov/timeseries/{series_id}"
        async with session.get(url, headers=headers, timeout=timeout) as response:
            response.raise_for_status()
            body = await response.text()
        observations = parse_bls_timeseries_html(body)
        if not observations:
            raise ValueError(f"BLS public time-series page contained no monthly observations: {series_id}")
        return series_id, observations

    fetched = await asyncio.gather(*(fetch_series(series_id) for series_id in SERIES.values()))
    series_data = dict(fetched)
    reference_month = latest_bls_reference_month(series_data)
    if not reference_month:
        raise ValueError("BLS Public Data API returned no complete monthly employment observations")
    result = build_employment_metrics(
        reference_month,
        series_data[SERIES["payrolls"]],
        series_data[SERIES["unemployment"]],
        series_data[SERIES["earnings"]],
    )
    if not result:
        raise ValueError(f"BLS employment series are incomplete for {reference_month}")
    result["status"] = "actuals_from_bls_public_timeseries_" + result["data_vintage"]
    result["source"] = "U.S. Bureau of Labor Statistics (public time-series data · " + result["data_vintage"] + ")"
    result["source_url"] = "https://data.bls.gov/timeseries/CES0000000001"
    return result


async def publish_employment_update(item, hub, store):
    """Attach official employment values to a matching calendar event or publish a dated-as-detected data update."""
    from .calendar import attach_release_metrics_to_calendar
    from .storage import write_store

    attached = await attach_release_metrics_to_calendar(hub, item, store)
    if attached:
        return {"attached_events": attached, "standalone_published": False}

    # A missing or differently named calendar row must not discard valid data.
    # Keep detection time explicit: latest BLS/FRED series are not the original
    # BLS release timestamp and must never be presented as one.
    item = dict(item)
    source_name = str(item.get("source") or "employment data")
    if "Bureau of Labor Statistics" in source_name:
        summary = (
            "Latest available monthly employment indicators from official BLS public time-series pages. "
            "These are latest series values and may include revisions, not a preserved first-release vintage. "
            "The timestamp is when Market Radar detected the data."
        )
    else:
        summary = (
            "Latest available monthly employment indicators from FRED's public series. "
            "These are current revised series values, not a preserved first-release BLS vintage. "
            "The timestamp is when Market Radar detected the data."
        )
    item.update({
        "event_type": "macro_release_update",
        "category": "Macro",
        "summary": summary,
        "timestamp_type": "server_detection_time",
        "bootstrap_snapshot": True,
        "detected": datetime.now(timezone.utc).isoformat(),
    })
    if store.has_seen(item["id"]):
        await write_store(store, "update_item", item)
        await hub.publish("story_update", item)
    else:
        from .cross_source import publish_source_event
        published = await publish_source_event(item, store, hub)
        if published is None and not store.has_seen(item["id"]):
            raise RuntimeError("Employment data could not be persisted as a standalone update")
    return {"attached_events": 0, "standalone_published": True}


async def run_fred_csv_fallback(session, store, hub, collector):
    # Refresh official public series pages every four hours; FRED CSV is only
    # queried if the BLS pages are unavailable.
    interval = max(14400, int(os.getenv("BLS_EMPLOYMENT_FALLBACK_INTERVAL_SECONDS", "14400")))
    timeout = aiohttp.ClientTimeout(total=45, connect=12, sock_read=35)
    retry_delay = interval
    await asyncio.sleep(25)
    while True:
        next_sleep = interval
        bls_health = collector.source_health.get("US BLS Employment Situation", {})
        bls_api_health = collector.source_health.get("BLS Employment Time Series", {})
        if bls_health.get("status") != "ok" and bls_api_health.get("status") != "ok":
            started = time.perf_counter()
            attempted_at = datetime.now(timezone.utc).isoformat()
            try:
                bls_started = time.perf_counter()
                collector.source_health["BLS Employment Time Series"] = {
                    "status": "checking", "last_attempt": attempted_at,
                    "transport": "official BLS public time-series pages",
                }
                log.info("BLS public time-series employment fallback started")
                bls_metrics = await fetch_latest_bls_employment_metrics(session)
                bls_period = datetime.strptime(bls_metrics["reference_month"], "%B %Y").strftime("%Y-%m")
                bls_item = {
                    "id": "bls-employment-" + bls_period,
                    "title": "The Employment Situation - " + bls_metrics["reference_month"],
                    "source": bls_metrics["source"],
                    "source_url": bls_metrics["source_url"],
                    "link": "https://www.bls.gov/news.release/empsit.nr0.htm",
                    "published": datetime.now(timezone.utc).isoformat(),
                    "timestamp_type": "server_detection_time",
                    "release_metrics": bls_metrics,
                }
                publication = await publish_employment_update(bls_item, hub, store)
                collector._set_source_health(
                    "BLS Employment Time Series", "ok",
                    last_success=datetime.now(timezone.utc).isoformat(),
                    last_attempt=attempted_at,
                    last_ms=round((time.perf_counter() - bls_started) * 1000, 2),
                    data_period=bls_period,
                    reference_month=bls_metrics["reference_month"],
                    payroll_change=bls_metrics["nonfarm_payroll_change"],
                    unemployment_rate=bls_metrics["unemployment_rate_percent"],
                    average_hourly_earnings=bls_metrics["average_hourly_earnings_usd"],
                    transport="official BLS public time-series pages",
                    attached_events=publication["attached_events"],
                    standalone_published=publication["standalone_published"],
                    data_vintage=bls_metrics.get("data_vintage"),
                    last_error=None,
                )
                collector.source_health["FRED Employment CSV"] = {
                    "status": "standby",
                    "standby_reason": "Official BLS public time-series pages supplied current employment series",
                    "transport": "direct FRED public CSV export",
                    "last_checked": datetime.now(timezone.utc).isoformat(),
                }
                log.info(
                    "BLS employment data published: period=%s payroll_change=%s unemployment=%.1f%% earnings=$%.2f attached_events=%d standalone=%s",
                    bls_period, bls_metrics["nonfarm_payroll_change"],
                    bls_metrics["unemployment_rate_percent"],
                    bls_metrics["average_hourly_earnings_usd"],
                    publication["attached_events"], publication["standalone_published"],
                )
                await asyncio.sleep(interval)
                continue
            except asyncio.CancelledError:
                raise
            except Exception as bls_exc:
                collector._set_source_health(
                    "BLS Employment Time Series", "error",
                    last_attempt=attempted_at,
                    last_error=(str(bls_exc).strip() or type(bls_exc).__name__)[:180],
                    last_ms=round((time.perf_counter() - started) * 1000, 2),
                    transport="official BLS public time-series pages",
                )
                log.warning("BLS public time-series employment fallback failed: %s: %s",
                            type(bls_exc).__name__, str(bls_exc)[:180])

            started = time.perf_counter()
            attempted_at = datetime.now(timezone.utc).isoformat()
            prior = collector.source_health.get("FRED Employment CSV", {})
            collector.source_health["FRED Employment CSV"] = {
                **prior, "status": "checking", "last_attempt": attempted_at,
                "transport": "direct FRED public CSV export",
            }
            log.info("FRED employment CSV refresh started")
            try:
                headers = {"User-Agent": "MarketRadar/1.0 (public FRED CSV data)", "Accept": "text/csv"}
                async with session.get(FRED_CSV_URL, headers=headers, timeout=timeout) as response:
                    response.raise_for_status()
                    body = await response.text()
                    http_status = response.status
                log.info("FRED employment CSV fetched: HTTP %s, %d bytes", http_status, len(body.encode("utf-8")))
                metrics = parse_fred_employment_csv(body)
                if not metrics:
                    raise ValueError("FRED CSV did not contain two adjacent monthly PAYEMS/UNRATE observations")
                item = {
                    "id": "fred-employment-" + metrics["data_period"],
                    "title": "U.S. employment indicators - " + metrics["reference_month"],
                    "source": metrics["source"],
                    "source_url": metrics["source_url"],
                    "published": datetime.now(timezone.utc).isoformat(),
                    "timestamp_type": metrics["timestamp_type"],
                    "link": metrics["source_url"],
                    "release_metrics": {
                        "indicator": "NFP",
                        "source": metrics["source"],
                        "source_url": metrics["source_url"],
                        "status": metrics["status"],
                        "reference_month": metrics["reference_month"],
                        "nonfarm_payroll_change": metrics["nonfarm_payroll_change"],
                        "unemployment_rate_percent": metrics["unemployment_rate_percent"],
                        "average_hourly_earnings_usd": None,
                        "forecast": None,
                        "revisions": [],
                        "forecast_status": "not_available_from_fred_series",
                    },
                }
                publication = await publish_employment_update(item, hub, store)
                attached = publication["attached_events"]
                collector._set_source_health(
                    "FRED Employment CSV", "ok",
                    last_success=datetime.now(timezone.utc).isoformat(),
                    last_ms=round((time.perf_counter() - started) * 1000, 2),
                    data_period=metrics["data_period"],
                    payroll_change=metrics["nonfarm_payroll_change"],
                    unemployment_rate=metrics["unemployment_rate_percent"],
                    last_error=None,
                    transport="direct FRED public CSV export",
                    last_attempt=attempted_at,
                    http_status=http_status,
                    response_bytes=len(body.encode("utf-8")),
                    attached_events=attached,
                    standalone_published=publication["standalone_published"],
                )
                log.info(
                    "FRED employment data published: period=%s payroll_change=%s unemployment=%.1f%% attached_events=%d standalone=%s",
                    metrics["data_period"], metrics["nonfarm_payroll_change"],
                    metrics["unemployment_rate_percent"], attached,
                    publication["standalone_published"],
                )
                retry_delay = interval
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                retry_delay = min(21600, max(interval, retry_delay * 2))
                next_sleep = retry_delay
                collector._set_source_health(
                    "FRED Employment CSV", "error",
                    last_error=(str(exc).strip() or type(exc).__name__)[:180],
                    last_attempt=attempted_at,
                    next_retry_in_seconds=retry_delay,
                    last_ms=round((time.perf_counter() - started) * 1000, 2),
                    transport="direct FRED public CSV export",
                )
                log.warning("FRED employment CSV refresh failed: %s: %s; retry_in=%ss",
                            type(exc).__name__, str(exc)[:180], retry_delay)
        await asyncio.sleep(next_sleep)
