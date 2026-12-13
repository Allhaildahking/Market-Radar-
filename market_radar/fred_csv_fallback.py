"""Direct, keyless FRED CSV fallback for monthly US employment indicators.

This uses FRED's public graph CSV export rather than a third-party RSS mirror.
It is secondary statistical data, not a BLS release headline or first-release
vintage. Values are attached only to an existing scheduled calendar event.
"""
import asyncio
import csv
import io
import logging
import os
import time
from datetime import datetime, timezone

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


async def publish_fred_employment_update(item, hub, store):
    """Attach FRED values to a matching calendar event or publish a dated-as-detected data update."""
    from .calendar import attach_release_metrics_to_calendar
    from .storage import write_store

    attached = await attach_release_metrics_to_calendar(hub, item, store)
    if attached:
        return {"attached_events": attached, "standalone_published": False}

    # A missing or differently named calendar row must not discard valid data.
    # Keep detection time explicit: FRED's latest series are not the original
    # BLS release timestamp and must never be presented as one.
    item = dict(item)
    item.update({
        "event_type": "macro_release_update",
        "category": "Macro",
        "summary": (
            "Latest available monthly employment indicators from FRED's public series. "
            "These are current revised series values, not a preserved first-release BLS vintage. "
            "The timestamp is when Market Radar detected the data."
        ),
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
            raise RuntimeError("FRED data could not be persisted as a standalone update")
    return {"attached_events": 0, "standalone_published": True}


async def run_fred_csv_fallback(session, store, hub, collector):
    interval = max(300, int(os.getenv("FRED_FALLBACK_INTERVAL_SECONDS", "900")))
    timeout = aiohttp.ClientTimeout(total=45, connect=12, sock_read=35)
    retry_delay = interval
    await asyncio.sleep(25)
    while True:
        next_sleep = interval
        bls_health = collector.source_health.get("US BLS Employment Situation", {})
        if bls_health.get("status") != "ok":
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
                publication = await publish_fred_employment_update(item, hub, store)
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
