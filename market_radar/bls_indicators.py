"""Free official BLS principal-indicator snapshots from public time-series pages."""
import asyncio
import hashlib
import logging
import os
import time
from datetime import datetime, timezone

import aiohttp

from .fred_csv_fallback import parse_bls_timeseries_html
from .intelligence import source_event
from .cross_source import publish_source_event
from .calendar import attach_release_metrics_to_calendar

log = logging.getLogger("market_radar.bls_indicators")

SERIES = {
    "cpi": {
        "id": "CUSR0000SA0",
        "label": "CPI-U, all items, seasonally adjusted",
        "unit": "index",
    },
    "ppi": {
        "id": "WPSFD4",
        "label": "PPI final demand, seasonally adjusted",
        "unit": "index",
    },
    "jolts_openings": {
        "id": "JTS100000000000000JOL",
        "label": "JOLTS job openings, total nonfarm",
        "unit": "thousand jobs",
    },
}
BASE_URL = "https://data.bls.gov/timeseries/{series_id}"
TIMEOUT = aiohttp.ClientTimeout(total=35, connect=10, sock_read=25)


def latest_pair(observations):
    keys = sorted(observations)
    if len(keys) < 2:
        raise ValueError("BLS series has fewer than two monthly observations")
    current_key, previous_key = keys[-1], keys[-2]
    return {
        "period": f"{current_key[0]}-{current_key[1][1:]}",
        "value": observations[current_key]["value"],
        "previous_period": f"{previous_key[0]}-{previous_key[1][1:]}",
        "previous_value": observations[previous_key]["value"],
    }


def build_indicators_snapshot(series_observations):
    values = {}
    for name, spec in SERIES.items():
        observations = series_observations.get(spec["id"]) or {}
        pair = latest_pair(observations)
        change = round(pair["value"] - pair["previous_value"], 3)
        percent = round(change / pair["previous_value"] * 100, 3) if pair["previous_value"] else None
        values[name] = {
            **pair,
            "change": change,
            "change_percent": percent,
            "label": spec["label"],
            "unit": spec["unit"],
            "series_id": spec["id"],
        }
    return values


async def fetch_bls_principal_indicators(session):
    headers = {
        "User-Agent": "MarketRadar/1.0 (official BLS public time-series data)",
        "Accept": "text/html,application/xhtml+xml",
    }

    async def fetch_one(name, spec):
        url = BASE_URL.format(series_id=spec["id"])
        async with session.get(url, headers=headers, timeout=TIMEOUT) as response:
            response.raise_for_status()
            body = await response.text()
        observations = parse_bls_timeseries_html(body)
        if len(observations) < 2:
            raise ValueError(f"BLS returned no usable monthly observations for {name}")
        return spec["id"], observations

    fetched = await asyncio.gather(*(fetch_one(name, spec) for name, spec in SERIES.items()))
    return build_indicators_snapshot(dict(fetched))


def make_snapshot_item(indicators, detected_at=None):
    detected = detected_at or datetime.now(timezone.utc).isoformat()
    identity = "|".join(
        f"{name}:{value['period']}:{value['value']}"
        for name, value in sorted(indicators.items())
    )
    item_id = "bls-principal-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20]
    cpi, ppi, jolts = indicators["cpi"], indicators["ppi"], indicators["jolts_openings"]
    title = "BLS principal indicators: CPI, PPI and job openings"
    summary = (
        f"Latest official BLS series observations detected {detected}. "
        f"CPI-U: {cpi['value']:.3f} ({cpi['period']}, {cpi['change_percent']:+.3f}% m/m); "
        f"PPI final demand: {ppi['value']:.3f} ({ppi['period']}, {ppi['change_percent']:+.3f}% m/m); "
        f"JOLTS job openings: {jolts['value']:,.0f} thousand ({jolts['period']}, "
        f"{jolts['change_percent']:+.3f}% m/m). "
        "These are latest revised series observations, not first-release vintages or market-consensus surprises."
    )
    return {
        "id": item_id,
        # The snapshot identity is derived from the exact series values. Reuse
        # it as the dedupe key too; the canonical report URL is constant and
        # would otherwise suppress every later revised snapshot as a duplicate.
        "dedupe_key": item_id,
        "title": title,
        "source": "U.S. Bureau of Labor Statistics",
        "source_url": "https://data.bls.gov/timeseries/",
        "link": "https://data.bls.gov/timeseries/",
        "published": detected,
        "detected": detected,
        "timestamp_type": "server_detection_time",
        "event_type": "macro_release_update",
        "bootstrap_snapshot": True,
        "category": "Macro",
        "feed_category": "economic_data",
        "summary": summary,
        "level": "MEDIUM",
        "impact": "MEDIUM",
        "score": 5,
        "assets": ["USD / DXY", "GOLD / XAUUSD", "US BONDS", "EQUITIES"],
        "bias": "NEUTRAL",
        "reason": "Latest official BLS inflation and labor-demand series",
        "source_fallback": "official_bls_public_timeseries",
        "verification_status": "OFFICIAL_BLS_SERIES_LATEST_REVISED_VALUES",
        "release_metrics": {
            "indicator": "BLS_PRINCIPAL_INDICATORS",
            "source": "U.S. Bureau of Labor Statistics",
            "status": "latest_revised_series_values",
            "timestamp_type": "server_detection_time",
            "indicators": indicators,
        },
    }


async def attach_principal_indicators_to_calendar(indicators, hub, store, detected_at):
    """Attach revised BLS series observations to their matching official schedule events."""
    names = {
        "cpi": ("CPI", "Consumer Price Index"),
        "ppi": ("PPI", "Producer Price Index"),
        "jolts_openings": ("JOLTS", "Job Openings and Labor Turnover Survey"),
    }
    attached = 0
    source = "U.S. Bureau of Labor Statistics (public time-series data · latest revised series)"
    for key, value in indicators.items():
        indicator, title = names[key]
        reference_month = datetime.strptime(value["period"], "%Y-%m").strftime("%B %Y")
        metrics = {
            "indicator": indicator,
            "status": "latest_revised_series_values",
            "source": source,
            "source_url": BASE_URL.format(series_id=value["series_id"]),
            "reference_month": reference_month,
            "actual": {
                "value": value["value"],
                "change": value["change"],
                "change_percent": value["change_percent"],
                "unit": value["unit"],
                "period": value["period"],
            },
            "previous": {
                "value": value["previous_value"],
                "period": value["previous_period"],
            },
            "forecast": None,
            "data_vintage": "latest_revised",
            "timestamp_type": "server_detection_time",
        }
        release = {
            "id": f"bls-{indicator.lower()}-{value['period']}",
            "title": f"{title} - {reference_month}",
            "source": "U.S. Bureau of Labor Statistics",
            "source_url": metrics["source_url"],
            "published": detected_at,
            "timestamp_type": "server_detection_time",
            "release_metrics": metrics,
        }
        attached += await attach_release_metrics_to_calendar(hub, release, store)
    return attached


async def run_bls_principal_indicators(session, store, hub, collector):
    interval = max(21600, int(os.getenv("BLS_PRINCIPAL_INDICATORS_INTERVAL_SECONDS", "21600")))
    await asyncio.sleep(30)
    while True:
        attempted = datetime.now(timezone.utc).isoformat()
        started = time.perf_counter()
        collector.source_health["US BLS Principal Economic Indicators"] = {
            "status": "checking",
            "last_attempt": attempted,
            "transport": "official BLS public time-series pages",
        }
        try:
            indicators = await fetch_bls_principal_indicators(session)
            detected_at = datetime.now(timezone.utc).isoformat()
            item = make_snapshot_item(indicators, detected_at)
            event = source_event(item, "official_economic_release")
            published = await publish_source_event(event, store, hub)
            calendar_events_updated = await attach_principal_indicators_to_calendar(
                indicators, hub, store, detected_at
            )
            if published is None and not store.has_seen(item["id"]):
                raise RuntimeError("BLS principal indicator snapshot was not persisted")
            health_values = {
                name: {
                    "period": value["period"],
                    "value": value["value"],
                    "change_percent": value["change_percent"],
                    "series_id": value["series_id"],
                }
                for name, value in indicators.items()
            }
            collector._set_source_health(
                "US BLS Principal Economic Indicators",
                "ok",
                last_attempt=attempted,
                last_success=datetime.now(timezone.utc).isoformat(),
                last_ms=round((time.perf_counter() - started) * 1000, 2),
                transport="official BLS public time-series pages",
                indicators=health_values,
                calendar_events_updated=calendar_events_updated,
                published=bool(published),
                last_error=None,
            )
            log.info(
                "BLS principal indicators refreshed: %s; calendar_events_updated=%d",
                health_values, calendar_events_updated,
            )
            await asyncio.sleep(interval)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            delay = min(21600, max(300, interval // 2))
            collector._set_source_health(
                "US BLS Principal Economic Indicators",
                "error",
                last_attempt=attempted,
                last_error=(str(exc).strip() or type(exc).__name__)[:220],
                last_ms=round((time.perf_counter() - started) * 1000, 2),
                transport="official BLS public time-series pages",
                cooldown_seconds=delay,
            )
            log.warning("BLS principal indicator refresh failed: %s", str(exc)[:220])
            await asyncio.sleep(delay)
