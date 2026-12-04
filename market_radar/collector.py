import asyncio
import hashlib
import logging
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo
from bs4 import BeautifulSoup
from html import unescape

import aiohttp
import feedparser

from .classifier import classify, LEVELS
from .intelligence import source_event
from .cross_source import publish_source_event
from .latency import metrics
from .telegram import format_alert
from .release_data import parse_employment_situation

log = logging.getLogger("market_radar")

def iso_from_entry(entry):
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if parsed:
        import calendar
        return datetime.fromtimestamp(calendar.timegm(parsed), timezone.utc)
    raw = entry.get("published") or entry.get("updated")
    if raw:
        try:
            return parsedate_to_datetime(raw).astimezone(timezone.utc)
        except Exception:
            pass
    return None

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

def normalize(source: str, entry: dict) -> dict | None:
    title = clean_text(entry.get("title", ""), 350)
    link = (entry.get("link") or "").strip()
    if not title or not link:
        return None
    summary = clean_text(entry.get("summary", ""), 500)
    published_dt = iso_from_entry(entry)
    published = published_dt.isoformat() if published_dt else None
    identity = entry.get("id") or entry.get("guid") or link
    item_id = hashlib.sha256(f"{source}|{identity}".encode()).hexdigest()
    result = classify(title, summary)
    now = datetime.now(timezone.utc)
    delay = max(0, (now - published_dt).total_seconds()) if published_dt else None
    return {
        "id": item_id, "source": source, "title": title, "summary": summary,
        "link": link, "published": published, "detected": now.isoformat(),
        "delay": f"{delay:.1f}s" if delay is not None else None,
        "level": result.level, "score": result.score, "assets": result.assets,
        "reason": result.reason,
    }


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
    """Parse the current official BLS Employment Situation HTML release.

    This is a primary-source fallback for environments where BLS RSS returns
    403. It never invents a timestamp: the release timestamp is accepted only
    when the official embargo line is present in the page.
    """
    soup = BeautifulSoup(html, "html.parser")
    page_text = soup.get_text(" ", strip=True)
    heading = soup.find(["h1", "h2"])
    title = clean_text(heading.get_text(" ", strip=True) if heading else "", 350)
    if not title:
        title = clean_text(soup.title.get_text(" ", strip=True) if soup.title else "", 350)
    release_heading = re.search(
        r"THE EMPLOYMENT SITUATION\\s*[-–]\\s*(?P<month>[A-Za-z]+\\s+\\d{4})",
        page_text, re.IGNORECASE,
    )
    if release_heading:
        title = "The Employment Situation - " + release_heading.group("month")
    # BLS' HTML release commonly places the complete body in a <pre> block,
    # not semantic <p> elements. Prefer that canonical text, then fall back to
    # page text so minor template changes do not silently break extraction.
    pre = soup.find("pre")
    release_text = clean_text(pre.get_text(" ", strip=True), 20000) if pre else ""
    body_text = release_text or clean_text(page_text, 20000)
    if "nonfarm payroll employment" not in body_text.lower():
        return None
    summary = body_text
    if not title or not summary:
        return None

    published = None
    embargo = re.search(
        r"8:30\s*a\.m\.\s*\(ET\)\s*(?:[A-Za-z]+,?\s+)?"
        r"(?P<date>[A-Za-z]+\s+\d{1,2},\s+\d{4})",
        page_text, re.IGNORECASE,
    )
    if embargo:
        try:
            release_day = datetime.strptime(embargo.group("date"), "%B %d, %Y")
            eastern = ZoneInfo("America/New_York")
            published = release_day.replace(hour=8, minute=30, tzinfo=eastern).astimezone(timezone.utc).isoformat()
        except ValueError:
            published = None

    # The stable current-release URL may still contain the previous month
    # until BLS publishes the new edition. Never mark an old release as live.
    if not published or not published_is_fresh(published, max_age_hours=72):
        return None

    link = "https://www.bls.gov/news.release/empsit.nr0.htm"
    identity = f"{source_name}|{published}|{link}"
    item_id = hashlib.sha256(identity.encode()).hexdigest()
    classification = classify(title, summary)
    detected = datetime.now(timezone.utc).isoformat()
    delay = None
    if published:
        delay = max(0, (datetime.now(timezone.utc) - datetime.fromisoformat(published)).total_seconds())
    return {
        "id": item_id, "source": source_name, "title": title, "summary": summary,
        "link": link, "published": published, "detected": detected,
        "delay": f"{delay:.1f}s" if delay is not None else None,
        "level": classification.level, "score": classification.score,
        "assets": classification.assets, "reason": classification.reason,
        "release_metrics": parse_employment_situation(title, summary),
        "source_fallback": "official_bls_html",
        "source_url": link,
    }


class Collector:
    def __init__(self, session, store, telegram, feeds, interval, timeout,
                 min_level="MEDIUM", bootstrap_silent=True, hub=None):
        self.session, self.store, self.telegram = session, store, telegram
        self.feeds, self.interval = feeds, interval
        self.timeout = aiohttp.ClientTimeout(total=timeout)
        self.min_level = LEVELS.get(min_level, 2)
        self.bootstrap_silent, self.hub = bootstrap_silent, hub
        self.bootstrapped, self.source_health = set(), {}
        self.retry_until, self.retry_delay = {}, {}

    async def poll_one(self, feed):
        name, url = feed["name"], feed["url"]
        remaining = self.retry_until.get(name, 0) - time.monotonic()
        if remaining > 0:
            prior = self.source_health.get(name, {})
            self.source_health[name] = {**prior, "status": "cooldown",
                                        "cooldown_seconds": round(remaining)}
            return
        headers = self.store.source_headers(name)
        headers["User-Agent"] = "MarketRadar/1.0 (public RSS reader; contact configured by operator)"
        started = time.perf_counter()
        try:
            async with self.session.get(url, headers=headers, timeout=self.timeout) as response:
                if response.status == 403 and (feed.get("fallback_feed_url") or feed.get("fallback_url")):
                    item = None
                    transport = None
                    mirror_url = feed.get("fallback_feed_url")
                    if mirror_url:
                        try:
                            async with self.session.get(mirror_url, headers=headers, timeout=self.timeout) as mirror:
                                mirror.raise_for_status()
                                parsed_mirror = feedparser.parse(await mirror.read())
                            for entry in reversed(parsed_mirror.entries):
                                candidate = normalize(name, entry)
                                if candidate:
                                    candidate["release_metrics"] = parse_employment_situation(
                                        candidate["title"], clean_text(entry.get("summary", ""), 5000)
                                    )
                                    candidate["source_fallback"] = "official_bls_rss_mirror"
                                    candidate["source_url"] = candidate["link"]
                                    item = candidate
                                    break
                            if item:
                                transport = "official_rss_mirror"
                        except asyncio.CancelledError:
                            raise
                        except Exception as mirror_error:
                            log.warning("BLS official RSS mirror failed: %s", str(mirror_error)[:180])
                    if item is None and feed.get("fallback_url"):
                        async with self.session.get(feed["fallback_url"], headers=headers, timeout=self.timeout) as fallback:
                            fallback.raise_for_status()
                            html = await fallback.read()
                        item = parse_bls_release_html(html, name)
                        transport = "official_html_fallback"
                    if not item:
                        raise ValueError("Official BLS RSS mirror and HTML fallback returned no parseable release")
                    if not self.store.has_seen(item["id"]):
                        item["category"] = "Macro"
                        item["feed_category"] = feed.get("category", "economic_data")
                        event = source_event(item, "official_economic_release")
                        event["source_fallback"] = item.get("source_fallback", transport)
                        event["verification_status"] = "OFFICIAL_BLS_PRIMARY_SOURCE"
                        if self.hub:
                            await publish_source_event(event, self.store, self.hub)
                        else:
                            self.store.save_item(event)
                        if published_is_fresh(item.get("published")) and LEVELS[event["level"]] >= self.min_level:
                            await self.telegram.send(format_alert(event))
                    self.store.update_source(name, success=True)
                    self.source_health[name] = {
                        "status": "ok", "transport": transport,
                        "rss_http_status": 403, "last_success": datetime.now(timezone.utc).isoformat(),
                        "last_ms": round((time.perf_counter()-started)*1000, 2),
                        "release_published_at": item.get("published"),
                        "release_metrics_available": bool(item.get("release_metrics")),
                    }
                    return
                if response.status == 304:
                    self.retry_until.pop(name, None)
                    self.retry_delay.pop(name, None)
                    self.store.update_source(name, success=True)
                    self.source_health[name] = {"status": "ok", "last_success": datetime.now(timezone.utc).isoformat(),
                                                "last_ms": round((time.perf_counter()-started)*1000, 2), "not_modified": True}
                    return
                if response.status in {429, 503, 502, 504}:
                    try:
                        delay = int(response.headers.get("Retry-After", "60"))
                    except ValueError:
                        delay = 60
                    delay = max(30, min(900, delay))
                    self.retry_until[name] = time.monotonic() + delay
                    self.retry_delay[name] = delay
                    self.source_health[name] = {"status": "rate_limited" if response.status == 429 else "degraded",
                                                "http_status": response.status, "cooldown_seconds": delay,
                                                "last_error": f"HTTP {response.status}; retrying after cooldown"}
                    self.store.update_source(name, error=f"HTTP {response.status}; retry in {delay}s")
                    return
                response.raise_for_status()
                body = await response.read()
                parsed = feedparser.parse(body)
                if parsed.bozo and not parsed.entries:
                    raise ValueError("Feed returned invalid XML with no usable entries")
                self.store.update_source(name, etag=response.headers.get("ETag"),
                                         modified=response.headers.get("Last-Modified"), success=True)
            entries = parsed.entries
            self.retry_until.pop(name, None)
            self.retry_delay.pop(name, None)
            if name not in self.bootstrapped and self.bootstrap_silent:
                visible = 0
                archived = 0
                for entry in reversed(entries):
                    item = normalize(name, entry)
                    if not item or self.store.has_seen(item["id"]):
                        continue
                    if name == "US BLS Employment Situation":
                        item["release_metrics"] = parse_employment_situation(item["title"], clean_text(entry.get("summary", ""), 5000))
                    # On startup, publish recent headlines to the live terminal without
                    # sending alert notifications. Older/undated items remain archived.
                    if published_is_fresh(item.get("published")):
                        item["category"] = display_category(feed, item["assets"])
                        item["feed_category"] = feed.get("category", "publisher")
                        item["bootstrap_snapshot"] = True
                        event = source_event(item, feed.get("category", "publisher"))
                        event["bootstrap_snapshot"] = True
                        if self.hub:
                            await publish_source_event(event, self.store, self.hub)
                        else:
                            self.store.save_item(event)
                        visible += 1
                    else:
                        item["historical_seed"] = True
                        self.store.save_item(item)
                        archived += 1
                self.bootstrapped.add(name)
                log.info("Loaded %s recent headlines and archived %s older items from %s (no startup alerts)",
                         visible, archived, name)
            else:
                self.bootstrapped.add(name)
                for entry in reversed(entries):
                    item = normalize(name, entry)
                    if not item or self.store.has_seen(item["id"]):
                        continue
                    if name == "US BLS Employment Situation":
                        item["release_metrics"] = parse_employment_situation(item["title"], clean_text(entry.get("summary", ""), 5000))
                    # Undated or older-than-24h RSS entries belong in the archive, not live alerts.
                    if not published_is_fresh(item.get("published")):
                        item["historical_seed"] = True
                        self.store.save_item(item)
                        continue
                    item["category"] = display_category(feed, item["assets"])
                    item["feed_category"] = feed.get("category", "publisher")
                    event = source_event(item, feed.get("category", "publisher"))
                    if self.hub:
                        await publish_source_event(event, self.store, self.hub)
                    else:
                        self.store.save_item(event)
                    if LEVELS[event["level"]] >= self.min_level:
                        await self.telegram.send(format_alert(event))
            elapsed = (time.perf_counter() - started) * 1000
            metrics.record("rss_fetch_parse_publish", elapsed)
            self.source_health[name] = {"status": "ok", "last_success": datetime.now(timezone.utc).isoformat(), "last_ms": round(elapsed, 2), "entries": len(entries), "published_or_seeded": sum(1 for entry in entries if normalize(name, entry) is not None)}
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            error_text = str(exc).strip() or type(exc).__name__
            log.warning("Feed %s failed: %s", name, error_text)
            delay = min(900, max(30, self.retry_delay.get(name, 15) * 2))
            self.retry_delay[name] = delay
            self.retry_until[name] = time.monotonic() + delay
            self.store.update_source(name, error=error_text[:250])
            self.source_health[name] = {"status": "error", "last_error": error_text[:180],
                                        "cooldown_seconds": delay,
                                        "last_success": self.source_health.get(name, {}).get("last_success")}

    async def run_forever(self):
        log.info("Starting %d feeds; interval=%ss", len(self.feeds), self.interval)
        while True:
            started = time.perf_counter()
            await asyncio.gather(*(self.poll_one(feed) for feed in self.feeds))
            await asyncio.sleep(max(0.5, self.interval - (time.perf_counter() - started)))
