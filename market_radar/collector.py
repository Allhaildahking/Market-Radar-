import asyncio
import hashlib
import logging
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit
from bs4 import BeautifulSoup

import aiohttp
import feedparser

from .classifier import classify, LEVELS
from .intelligence import source_event
from .cross_source import publish_source_event
from .latency import metrics
from .release_data import parse_bls_release_metrics, parse_employment_situation
from .events import market_event, market_event_from_item
from .storage import write_store

log = logging.getLogger("market_radar")

def _entry_datetime(entry, field):
    parsed = entry.get(f"{field}_parsed")
    if parsed:
        import calendar
        return datetime.fromtimestamp(calendar.timegm(parsed), timezone.utc)
    raw = entry.get(field)
    if raw:
        try:
            value = parsedate_to_datetime(raw)
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            return value.astimezone(timezone.utc)
        except (TypeError, ValueError, OverflowError):
            pass
    return None


def iso_from_entry(entry):
    """Return the publisher's original publication time only; never substitute updated time."""
    return _entry_datetime(entry, "published")


def updated_from_entry(entry):
    """Return the publisher's separate modification/update time, when supplied."""
    return _entry_datetime(entry, "updated")

def published_is_fresh(value, max_age_hours=None):
    if max_age_hours is None:
        import os
        max_age_hours = max(1, int(os.getenv("NEWS_MAX_AGE_HOURS", "1")))

    if not value:
        return False
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - stamp.astimezone(timezone.utc)).total_seconds()
        return -300 <= age <= max_age_hours * 3600
    except (TypeError, ValueError):
        return False


def clean_text(value: str, limit=500):
    value = re.sub(r"<[^>]+>", " ", value or "")
    return re.sub(r"\s+", " ", unescape(value)).strip()[:limit]

def retry_after_seconds(value, fallback=300, minimum=30, maximum=21600):
    """Parse delta-seconds or HTTP-date Retry-After headers with bounded backoff."""
    delay = None
    if value:
        try:
            delay = int(value)
        except (TypeError, ValueError):
            try:
                retry_at = parsedate_to_datetime(str(value))
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=timezone.utc)
                delay = int((retry_at - datetime.now(timezone.utc)).total_seconds())
            except (TypeError, ValueError, OverflowError):
                delay = None
    if delay is None:
        delay = fallback
    return max(minimum, min(maximum, int(delay)))

def normalize(source: str, entry: dict, transport="rss", is_original_source=False, fetched_at=None) -> dict | None:
    title = clean_text(entry.get("title", ""), 350)
    link = (entry.get("link") or entry.get("url") or "").strip()
    try:
        parsed_link = urlsplit(link)
        if parsed_link.scheme.lower() not in {"http", "https"} or not parsed_link.hostname:
            link = ""
    except ValueError:
        link = ""
    if not title:
        return None
    summary = clean_text(entry.get("summary", "") or entry.get("description", ""), 500)
    published_dt = iso_from_entry(entry)
    updated_dt = updated_from_entry(entry)
    now = datetime.now(timezone.utc)
    fetched_stamp = fetched_at or now.isoformat()
    delay = max(0, (now - published_dt).total_seconds()) if published_dt else None
    result = classify(title, summary)
    event = market_event(
        source=source, transport=transport, title=title, url=link or None,
        published_at=published_dt, detected_at=now,
        payload={"summary": summary, "author": clean_text(entry.get("author") or entry.get("dc_creator") or "", 120) or None, "delay": f"{delay:.1f}s" if delay is not None else None,
                 "timestamps": {"published": published_dt.isoformat() if published_dt else None,
                                "first_seen": now.isoformat(), "fetched": fetched_stamp,
                                "classified": datetime.now(timezone.utc).isoformat()},
                 "updated_at": updated_dt.isoformat() if updated_dt else None,
                 "is_original_source": bool(is_original_source),
                 "level": result.level, "score": result.score, "assets": result.assets, "reason": result.reason,
                 "impact": result.impact, "bias": result.bias,
                 "importance_breakdown": result.importance_breakdown, "scoring_model": "weighted_v2"},
        impact=result.impact, assets=result.assets, bias=result.bias,
    )
    return event.to_item()


def display_category(feed: dict, assets: list[str] | None = None) -> str:
    """Map publisher/source taxonomy into stable terminal categories."""
    source_category = (feed or {}).get("category", "publisher")
    asset_set = set(assets or [])
    if "CRYPTO" in asset_set or source_category == "crypto_media":
        return "Crypto"
    if source_category in {"central_bank", "economic_data", "regulator"}:
        return "Macro"
    if source_category == "business_news":
        return "Business"
    if source_category == "world_news":
        return "News"
    if "EQUITIES" in asset_set or "STOCKS" in asset_set:
        return "Stocks"
    return "Finance"

def parse_bls_release_html(html: bytes | str, source_name="US BLS Employment Situation") -> dict | None:
    """Extract a newly published BLS Employment Situation report from its official page."""
    soup = BeautifulSoup(html, "html.parser")
    page_text = soup.get_text(" ", strip=True)
    # Some BLS page templates include unrelated preformatted blocks. Parse the
    # full document text so a stray <pre> cannot hide the actual release summary.
    summary = clean_text(page_text, 20000)
    if "nonfarm payroll employment" not in summary.lower():
        return None
    embargo = re.search(
        r"8:30\s*a\.m\.\s*\(ET\)\s*(?:[A-Za-z]+,?\s+)?"
        r"(?P<date>[A-Za-z]+\s+\d{1,2},\s+\d{4})",
        page_text, re.IGNORECASE,
    )
    if not embargo:
        return None
    try:
        released = datetime.strptime(embargo.group("date"), "%B %d, %Y")
        published = released.replace(hour=8, minute=30, tzinfo=ZoneInfo("America/New_York")).astimezone(timezone.utc)
    except ValueError:
        return None
    if not published_is_fresh(published.isoformat(), max_age_hours=72):
        return None
    heading = soup.find(["h1", "h2"])
    title = clean_text(heading.get_text(" ", strip=True) if heading else "The Employment Situation", 350)
    month = re.search(r"THE EMPLOYMENT SITUATION\s*[-–]\s*([A-Za-z]+\s+\d{4})", page_text, re.I)
    if month:
        title = "The Employment Situation - " + month.group(1).strip().title()
    link = "https://www.bls.gov/news.release/empsit.nr0.htm"
    item_id = hashlib.sha256(f"{source_name}|{published.isoformat()}|{link}".encode()).hexdigest()
    result = classify(title, summary)
    return {
        "id": item_id, "source": source_name, "title": title, "summary": summary,
        "link": link, "source_url": link, "published": published.isoformat(),
        "detected": datetime.now(timezone.utc).isoformat(), "level": result.level,
        "score": result.score, "assets": result.assets, "reason": result.reason,
        "bias": result.bias, "importance_breakdown": result.importance_breakdown, "scoring_model": "weighted_v2",
        "release_metrics": parse_employment_situation(title, summary),
        "source_fallback": "official_bls_html",
    }


def feed_timeout_for(feed: dict, default_seconds: float = 8) -> aiohttp.ClientTimeout:
    """Give known slow publisher feeds a bounded, source-specific request budget."""
    name = str(feed.get("name") or "")
    if name.startswith("US BLS"):
        seconds = max(20, float(default_seconds or 8))
    else:
        seconds = max(3, float(feed.get("timeout_seconds", default_seconds or 8)))
    return aiohttp.ClientTimeout(total=seconds)

class Collector:
    def __init__(self, session, store, telegram, feeds, interval, timeout,
                 min_level="MEDIUM", bootstrap_silent=True, hub=None, event_queue=None,
                 user_agent="MarketRadar/1.0"):
        self.session, self.store, self.telegram = session, store, telegram
        self.feeds, self.interval = feeds, interval
        self.timeout = aiohttp.ClientTimeout(total=timeout)
        self.min_level = LEVELS.get(min_level, 2)
        self.bootstrap_silent, self.hub = bootstrap_silent, hub
        self.event_queue = event_queue
        self.user_agent = str(user_agent or "MarketRadar/1.0").strip()
        self.bootstrapped, self.source_health = set(), {}
        self.retry_until, self.retry_delay = {}, {}

    def _set_source_health(self, name, status, **fields):
        prior = self.source_health.get(name, {})
        failures = 0 if status == "ok" else int(prior.get("consecutive_failures", 0)) + 1
        self.source_health[name] = {
            **prior, **fields, "status": status,
            "consecutive_failures": failures,
        }

    async def _publish_or_enqueue(self, item):
        if self.event_queue is not None:
            await self.event_queue.put(market_event_from_item(item, transport="rss"))
            return None
        if self.hub:
            return await publish_source_event(item, self.store, self.hub)
        await write_store(self.store, "save_item", item)
        return item

    async def poll_one(self, feed):
        name, url = feed["name"], feed["url"]
        remaining = self.retry_until.get(name, 0) - time.monotonic()
        if remaining > 0:
            prior = self.source_health.get(name, {})
            self.source_health[name] = {**prior, "status": "cooldown",
                                        "cooldown_seconds": round(remaining)}
            return
        headers = self.store.source_headers(name)
        headers["User-Agent"] = self.user_agent
        headers["Accept"] = "application/rss+xml, application/atom+xml, application/xml, text/xml, */*"
        started = time.perf_counter()
        fetched_at = datetime.now(timezone.utc).isoformat()
        feed_timeout = feed_timeout_for(feed, self.timeout.total or 8)
        try:
            async with self.session.get(url, headers=headers, timeout=feed_timeout) as response:
                if response.status in {403, 404, 429, 500, 502, 503, 504} and (feed.get("fallback_feed_url") or feed.get("fallback_url")):
                    item, transport = None, None
                    mirror_url = feed.get("fallback_feed_url")
                    if mirror_url:
                        try:
                            async with self.session.get(mirror_url, headers=headers, timeout=feed_timeout) as mirror:
                                mirror.raise_for_status()
                                mirror_body = await mirror.read()
                                fetched_at = datetime.now(timezone.utc).isoformat()
                                parsed_mirror = feedparser.parse(mirror_body)
                            for entry in reversed(parsed_mirror.entries):
                                candidate = normalize(name, entry, is_original_source=bool(feed.get("is_original_source")), fetched_at=fetched_at)
                                if candidate and feed.get("discovery_layer"):
                                    candidate["discovery_layer"] = feed["discovery_layer"]
                                    candidate["discovery_timestamp"] = candidate.get("published")
                                    candidate["source_timestamp"] = None
                                    candidate["publication_time_type"] = "discovery_indexed_at"
                                if candidate and feed.get("publisher_from_entry"):
                                    publisher = clean_text((entry.get("source") or {}).get("title") or "", 100)
                                    if publisher:
                                        candidate["source"] = publisher
                                if candidate and published_is_fresh(candidate.get("published"), max_age_hours=72):
                                    candidate["release_metrics"] = parse_bls_release_metrics(candidate["title"], clean_text(entry.get("summary", ""), 5000))
                                    candidate["source_fallback"] = "publisher_rss_fallback"
                                    candidate["source_url"] = candidate["link"]
                                    item, transport = candidate, "official_rss_mirror"
                                    break
                        except asyncio.CancelledError:
                            raise
                        except Exception as mirror_error:
                            log.warning("%s RSS fallback failed: %s", name, str(mirror_error)[:180])
                    if item is None and feed.get("fallback_url"):
                        try:
                            async with self.session.get(feed["fallback_url"], headers=headers, timeout=feed_timeout) as fallback:
                                fallback.raise_for_status()
                                html = await fallback.read()
                            item = parse_bls_release_html(html, name)
                            if item:
                                item["is_original_source"] = True
                                transport = "official_html_fallback"
                        except asyncio.CancelledError:
                            raise
                        except Exception as fallback_error:
                            log.warning("%s HTML fallback failed: %s", name, str(fallback_error)[:180])
                    if item is None:
                        raise ValueError(f"{name} RSS returned HTTP {response.status}; configured fallbacks had no current report")
                    if not self.store.has_seen(item["id"]):
                        item["category"] = "Macro"
                        item["feed_category"] = feed.get("category", "economic_data")
                        event = source_event(item, "official_economic_release")
                        event["source_fallback"] = item.get("source_fallback", transport)
                        event["verification_status"] = "OFFICIAL_PUBLISHER_PRIMARY_SOURCE"
                        published_event = await self._publish_or_enqueue(event)
                    self._set_source_health(name, "ok", transport=transport, rss_http_status=response.status,
                        last_success=datetime.now(timezone.utc).isoformat(),
                        last_ms=round((time.perf_counter()-started)*1000, 2),
                        release_published_at=item.get("published"),
                        release_metrics_available=bool(item.get("release_metrics")))
                    await write_store(self.store, "update_source", name, success=True)
                    return
                if response.status == 304:
                    self.retry_until.pop(name, None)
                    self.retry_delay.pop(name, None)
                    await write_store(self.store, "update_source", name, success=True)
                    self._set_source_health(name, "ok", last_success=datetime.now(timezone.utc).isoformat(),
                        last_ms=round((time.perf_counter()-started)*1000, 2), not_modified=True)
                    return
                if response.status in {429, 503, 502, 504}:
                    if response.status == 429:
                        delay = retry_after_seconds(response.headers.get("Retry-After"), fallback=900, minimum=900, maximum=21600)
                    else:
                        delay = retry_after_seconds(response.headers.get("Retry-After"), fallback=60, minimum=30, maximum=900)
                    self.retry_until[name] = time.monotonic() + delay
                    self.retry_delay[name] = delay
                    self._set_source_health(name, "rate_limited" if response.status == 429 else "degraded",
                        http_status=response.status, cooldown_seconds=delay,
                        last_error=f"HTTP {response.status}; retrying after cooldown")
                    await write_store(self.store, "update_source", name, error=f"HTTP {response.status}; retry in {delay}s")
                    return
                response.raise_for_status()
                body = await response.read()
                fetched_at = datetime.now(timezone.utc).isoformat()
                parsed = feedparser.parse(body)
                if parsed.bozo and not parsed.entries:
                    raise ValueError("Feed returned invalid XML with no usable entries")
                await write_store(self.store, "update_source", name, etag=response.headers.get("ETag"),
                                              modified=response.headers.get("Last-Modified"), success=True)
            entries = parsed.entries
            self.retry_until.pop(name, None)
            self.retry_delay.pop(name, None)
            if name not in self.bootstrapped and self.bootstrap_silent:
                visible = 0
                archived = 0
                for entry in reversed(entries):
                    item = normalize(name, entry, is_original_source=bool(feed.get("is_original_source")), fetched_at=fetched_at)
                    if item and feed.get("discovery_layer"):
                        item["discovery_layer"] = feed["discovery_layer"]
                        item["discovery_timestamp"] = item.get("published")
                        item["source_timestamp"] = None
                        item["publication_time_type"] = "discovery_indexed_at"
                    if item and feed.get("publisher_from_entry"):
                        publisher = clean_text((entry.get("source") or {}).get("title") or "", 100)
                        if publisher:
                            item["source"] = publisher
                    if not item or self.store.has_seen(item["id"]):
                        continue
                    if name.startswith("US BLS"):
                        item["release_metrics"] = parse_bls_release_metrics(item["title"], clean_text(entry.get("summary", ""), 5000))
                    # On startup, publish recent headlines to the live terminal without
                    # sending alert notifications. Older/undated items remain archived.
                    if published_is_fresh(item.get("published")):
                        item["category"] = display_category(feed, item["assets"])
                        item["feed_category"] = feed.get("category", "publisher")
                        item["bootstrap_snapshot"] = True
                        event = source_event(item, feed.get("category", "publisher"))
                        event["bootstrap_snapshot"] = True
                        await self._publish_or_enqueue(event)
                        visible += 1
                    else:
                        item["historical_seed"] = True
                        await write_store(self.store, "save_item", item)
                        archived += 1
                self.bootstrapped.add(name)
                log.info("Loaded %s recent headlines and archived %s older items from %s (no startup alerts)",
                         visible, archived, name)
            else:
                self.bootstrapped.add(name)
                for entry in reversed(entries):
                    item = normalize(name, entry, is_original_source=bool(feed.get("is_original_source")), fetched_at=fetched_at)
                    if item and feed.get("preserve_source_copy"):
                        item["preserve_source_copy"] = True
                    if item and feed.get("discovery_layer"):
                        item["discovery_layer"] = feed["discovery_layer"]
                        item["discovery_timestamp"] = item.get("published")
                        item["source_timestamp"] = None
                        item["publication_time_type"] = "discovery_indexed_at"
                    if item and feed.get("publisher_from_entry"):
                        publisher = clean_text((entry.get("source") or {}).get("title") or "", 100)
                        if publisher:
                            item["source"] = publisher
                    if not item or self.store.has_seen(item["id"]):
                        continue
                    if name.startswith("US BLS"):
                        item["release_metrics"] = parse_bls_release_metrics(item["title"], clean_text(entry.get("summary", ""), 5000))
                    # Undated or older-than-window RSS entries belong in the archive, not live alerts.
                    if not published_is_fresh(item.get("published")):
                        item["historical_seed"] = True
                        await write_store(self.store, "save_item", item)
                        continue
                    item["category"] = display_category(feed, item["assets"])
                    item["feed_category"] = feed.get("category", "publisher")
                    event = source_event(item, feed.get("category", "publisher"))
                    published_event = await self._publish_or_enqueue(event)
            elapsed = (time.perf_counter() - started) * 1000
            metrics.record("rss_fetch_parse_publish", elapsed)
            self._set_source_health(name, "ok", last_success=datetime.now(timezone.utc).isoformat(),
                last_ms=round(elapsed, 2), entries=len(entries),
                published_or_seeded=sum(1 for entry in entries if normalize(name, entry, is_original_source=bool(feed.get("is_original_source"))) is not None))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            error_text = str(exc).strip() or type(exc).__name__
            log.warning("Feed %s failed: %s", name, error_text)
            delay = min(900, max(30, self.retry_delay.get(name, 15) * 2))
            self.retry_delay[name] = delay
            self.retry_until[name] = time.monotonic() + delay
            await write_store(self.store, "update_source", name, error=error_text[:250])
            self._set_source_health(name, "error", last_error=error_text[:180],
                cooldown_seconds=delay,
                last_success=self.source_health.get(name, {}).get("last_success"))

    async def run_forever(self):
        log.info("Starting %d independent feeds; interval=%ss", len(self.feeds), self.interval)

        async def poll_loop(feed):
            # A slow or rate-limited publisher must not delay every other feed.
            while True:
                started = time.monotonic()
                await self.poll_one(feed)
                elapsed = time.monotonic() - started
                await asyncio.sleep(max(0.5, self.interval - elapsed))

        await asyncio.gather(*(poll_loop(feed) for feed in self.feeds))
