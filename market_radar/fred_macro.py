"""Secondary FRED-derived employment snapshot via a public GitHub-hosted RSS mirror.

This is not the official BLS release feed. It preserves the FRED series links and
mirror build time, and never invents a source publication timestamp or consensus.
"""
import asyncio
import hashlib
from email.utils import parsedate_to_datetime
import os
import re
import time
from datetime import datetime, timezone

import aiohttp
import feedparser



MIRROR_URLS = (
    "https://raw.githubusercontent.com/Fuyuki0/unlimitedpipe-feeds/main/public/us-indicators.xml",
    "https://feeds.daemonfill.dev/us-indicators.xml",
)
PAYEMS_URL = "https://fred.stlouisfed.org/series/PAYEMS"
UNRATE_URL = "https://fred.stlouisfed.org/series/UNRATE"
_PAYROLL_RE = re.compile(r"payrolls change:\s*([+-]?[\d,]+)\s+jobs\s+\((\d{4}-\d{2})\)", re.I)
_UNRATE_RE = re.compile(r"unemployment rate:\s*([\d.]+)%\s+\((\d{4}-\d{2})\)", re.I)


def _feed_updated_at(parsed, xml_body=""):
    value = parsed.feed.get("updated_parsed") or parsed.feed.get("published_parsed")
    if value:
        return datetime(*value[:6], tzinfo=timezone.utc)
    match = re.search(r"<lastBuildDate>\s*(.*?)\s*</lastBuildDate>", xml_body or "", re.I | re.S)
    if match:
        try:
            parsed_date = parsedate_to_datetime(match.group(1).strip())
            return parsed_date.astimezone(timezone.utc)
        except (TypeError, ValueError, OverflowError):
            return None
    return None


def build_nfp_snapshot_from_feed(xml_body, detected_at=None, max_age_days=75, max_feed_age_hours=48):
    """Pair PAYEMS and UNRATE for the latest common month in the mirror's RSS feed."""
    now = detected_at or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    parsed = feedparser.parse(xml_body or "")
    built_at = _feed_updated_at(parsed, xml_body)
    if not built_at or (now - built_at).total_seconds() > max_feed_age_hours * 3600:
        return None

    payrolls, rates = {}, {}
    for entry in parsed.entries:
        title = entry.get("title", "")
        match = _PAYROLL_RE.search(title)
        if match:
            payrolls[match.group(2)] = int(match.group(1).replace(",", ""))
            continue
        match = _UNRATE_RE.search(title)
        if match:
            rates[match.group(2)] = float(match.group(1))

    common_periods = sorted(set(payrolls) & set(rates))
    if not common_periods:
        return None
    period = common_periods[-1]
    period_date = datetime.strptime(period + "-01", "%Y-%m-%d").date()
    if (now.date() - period_date).days > max_age_days:
        return None

    payroll_change = payrolls[period]
    unemployment_rate = rates[period]
    reference_month = period_date.strftime("%B %Y")
    signed_jobs = f"{payroll_change:+,}"
    title = (f"U.S. employment indicators: payrolls {signed_jobs}; "
             f"unemployment {unemployment_rate:.1f}% ({reference_month})")
    summary = (
        f"Federal Reserve Economic Data for {reference_month}: payroll employment changed by "
        f"{signed_jobs} jobs and unemployment was {unemployment_rate:.1f}%. "
        "This monthly data snapshot is not the BLS Employment Situation report. Figures may be revised; "
        "no market consensus estimate is provided."
    )
    detected = now.astimezone(timezone.utc).isoformat()
    identity = f"FRED-PAYEMS|{period}|{payroll_change}|{unemployment_rate:.3f}"
    item_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return {
        "id": item_id,
        "source": "Federal Reserve Economic Data",
        "title": title,
        "summary": summary,
        "link": PAYEMS_URL,
        "source_url": PAYEMS_URL,
        "published": detected,
        "source_published_at": None,
        "detected": detected,
        "timestamp_type": "server_detection_time",
        "mirror_observed_at": built_at.isoformat(),
        "category": "Macro",
        "feed_category": "economic_data",
        "level": "HIGH",
        "impact": "HIGH",
        "score": 8,
        "assets": ["USD / DXY", "GOLD / XAUUSD", "FOREX", "EQUITIES"],
        "bias": "NEUTRAL",
        "reason": "Monthly employment indicators from Federal Reserve Economic Data",
        "event_type": "macro_release_snapshot",
        "data_period": period,
        "source_fallback": "unlimitedpipe_fred_rss_mirror",
        "verification_status": "SECONDARY_FRED_SERIES_BLS_DERIVED_VIA_PUBLIC_MIRROR",
        "release_metrics": {
            "indicator": "NFP",
            "source": "Federal Reserve Economic Data",
            "source_url": PAYEMS_URL,
            "status": "actuals_from_secondary_data",
            "reference_month": reference_month,
            "nonfarm_payroll_change": payroll_change,
            "unemployment_rate_percent": unemployment_rate,
            "average_hourly_earnings_usd": None,
            "revisions": [],
            "forecast": None,
            "forecast_status": "not_available_from_fred_series",
        },
    }


async def _fetch_mirror(session, timeout):
    errors = []
    headers = {"User-Agent": "MarketRadar/0.1 (secondary public macro feed)",
               "Accept": "application/rss+xml, application/xml, text/xml"}
    for url in MIRROR_URLS:
        try:
            async with session.get(url, headers=headers, timeout=timeout) as response:
                response.raise_for_status()
                body = await response.text()
                if not body.lstrip().startswith("<?xml") and "<rss" not in body[:500]:
                    raise ValueError("FRED mirror did not return RSS XML")
                return body, url
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            errors.append(f"{url}: {str(exc).strip() or type(exc).__name__}")
    raise RuntimeError("All public FRED mirror endpoints failed: " + " | ".join(errors))


async def run_fred_macro_fallback(session, store, hub, collector):
    """Use the public FRED mirror only to enrich the matching calendar release.

The mirror has no reliable publication timestamp, so it must never create a
reader-facing news headline or masquerade as a newly published report.
"""
    interval = max(300, int(os.getenv("FRED_FALLBACK_INTERVAL_SECONDS", "300")))
    timeout = aiohttp.ClientTimeout(total=12)
    await asyncio.sleep(20)  # Let the first BLS collection pass establish source health.
    retry_delay = interval
    while True:
        next_sleep = interval
        bls_health = collector.source_health.get("US BLS Employment Situation", {})
        if bls_health.get("status") == "ok":
            retry_delay = interval
        if bls_health.get("status") != "ok":
            started = time.perf_counter()
            try:
                body, mirror_url = await _fetch_mirror(session, timeout)
                item = build_nfp_snapshot_from_feed(body)
                if item is None:
                    raise ValueError("FRED mirror has no recent paired PAYEMS/UNRATE observations")
                item["source_url"] = item["link"]
                # This secondary series snapshot is data enrichment, not a news
                # article. Keep it out of the headline stream and attach its values
                # only to the already scheduled economic-calendar release.
                from .calendar import attach_release_metrics_to_calendar
                await attach_release_metrics_to_calendar(hub, item, store)
                retry_delay = interval
                collector._set_source_health(
                    "FRED Macro Mirror", "ok",
                    last_success=datetime.now(timezone.utc).isoformat(),
                    last_ms=round((time.perf_counter() - started) * 1000, 2),
                    data_period=item["data_period"],
                    mirror_observed_at=item["mirror_observed_at"],
                    last_error=None,
                    transport="public GitHub-hosted FRED RSS mirror",
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                retry_delay = min(21600, max(interval, retry_delay * 2))
                next_sleep = retry_delay
                collector._set_source_health(
                    "FRED Macro Mirror", "error",
                    last_error=(str(exc).strip() or type(exc).__name__)[:180],
                    next_retry_in_seconds=retry_delay,
                    last_ms=round((time.perf_counter() - started) * 1000, 2),
                )
        await asyncio.sleep(next_sleep)
