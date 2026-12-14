"""GDELT discovery with a public Google News RSS fallback when GDELT is unavailable."""
import asyncio
import logging
import os
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlencode

import aiohttp
import feedparser

from .collector import normalize, published_is_fresh
from .intelligence import source_event
from .cross_source import publish_source_event

log = logging.getLogger("market_radar.gdelt")
BASE = "https://api.gdeltproject.org/api/v2/doc/doc"
GOOGLE_NEWS_BASE = "https://news.google.com/rss/search"
REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=35, connect=8, sock_read=25)
GOOGLE_TIMEOUT = aiohttp.ClientTimeout(total=20, connect=6, sock_read=15)
STOP = {"the","and","for","with","from","that","this","after","before","says","said","into","over","will","has","have","are","was","were","its","new","today","about"}


class GDELTRateLimited(Exception):
    def __init__(self, retry_after=None):
        super().__init__("GDELT rate limit reached")
        self.retry_after = retry_after


def parse_retry_after(value, fallback=1800):
    """Honor both delta-seconds and HTTP-date Retry-After headers."""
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
    return max(1800, min(21600, int(delay)))


def google_news_url(query):
    return GOOGLE_NEWS_BASE + "?" + urlencode({
        "q": query, "hl": "en-US", "gl": "US", "ceid": "US:en",
    })


def google_news_entries(body):
    parsed = feedparser.parse(body or b"")
    return parsed.entries


class GDELTDiscovery:
    def __init__(self, session, store, hub, interval=None, queries=None):
        self.session, self.store, self.hub = session, store, hub
        self.interval = max(300, int(interval or os.getenv("GDELT_POLL_INTERVAL_SECONDS", "900")))
        self.targeted_interval = max(30, int(os.getenv("GDELT_TARGETED_INTERVAL_SECONDS", "60")))
        self.backoff_seconds = 60
        self.consecutive_failures = 0
        self.last_attempt = None
        self.cooldown_until = 0.0
        self.rate_limited = False
        self.queries = queries or [
            "cryptocurrency OR bitcoin OR ethereum",
            "Federal Reserve OR inflation OR interest rates",
            "oil OR gold OR foreign exchange",
        ]
        self.pending = asyncio.Queue(maxsize=250)
        self.wakeup = asyncio.Event()
        self.enabled = True
        self.last_success = None
        self.last_error = None
        self.primary_last_attempt = None
        self.primary_last_success = None
        self.primary_last_error = None
        self.primary_status = "not_started"
        self.primary_cooldown_until = 0.0
        self.active_provider = None
        self.discovered = 0
        self.primary_discovered = 0
        self.fallback_discovered = 0
        self.targeted_searches = 0
        self.max_age_hours = max(1, int(os.getenv("GDELT_MAX_AGE_HOURS", "24")))
        self.rejected_stale = 0
        self.rejected_undated = 0
        self.initial_scan_pending = True

    def enqueue(self, item):
        title = (item.get("title") or "").strip()
        terms = [word for word in re.findall(r"[A-Za-z0-9]{3,}", title) if word.lower() not in STOP]
        unique = list(dict.fromkeys(terms))[:7]
        if len(unique) < 2:
            return False
        query = " OR ".join('"' + word.replace('"', "") + '"' for word in unique)
        try:
            self.pending.put_nowait({"query": query, "origin_id": item.get("id"), "title": title})
            self.wakeup.set()
            return True
        except asyncio.QueueFull:
            log.warning("GDELT targeted search queue full; skipping %s", item.get("id"))
            return False

    def _fresh_for_live_feed(self, item):
        published = item.get("published")
        if not published:
            self.rejected_undated += 1
            return False
        if not published_is_fresh(published, self.max_age_hours):
            self.rejected_stale += 1
            return False
        return True

    async def _fetch_gdelt(self, query):
        params = urlencode({
            "query": query, "mode": "ArtList", "format": "rss",
            "sort": "DateDesc", "maxrecords": 30,
        })
        async with self.session.get(
            BASE + "?" + params,
            headers={"User-Agent": "MarketRadar/1.0"},
            timeout=REQUEST_TIMEOUT,
        ) as response:
            if response.status == 429:
                raise GDELTRateLimited(response.headers.get("Retry-After"))
            response.raise_for_status()
            return feedparser.parse(await response.read()).entries

    async def _fetch_google_news(self, query):
        async with self.session.get(
            google_news_url(query),
            headers={"User-Agent": "MarketRadar/1.0", "Accept": "application/rss+xml, application/xml"},
            timeout=GOOGLE_TIMEOUT,
        ) as response:
            response.raise_for_status()
            body = await response.read()
        entries = google_news_entries(body)
        if not entries:
            raise ValueError("Google News RSS returned no entries")
        return entries

    async def _publish_entries(self, entries, query, provider):
        published_count = 0
        for entry in reversed(entries):
            publisher = entry.get("source")
            if isinstance(publisher, dict):
                publisher = publisher.get("title")
            source = str(publisher or ("GDELT" if provider == "GDELT" else "Google News RSS")).strip()
            item = normalize(source, entry, transport="gdelt" if provider == "GDELT" else "google_news_rss")
            if not item or not self._fresh_for_live_feed(item) or self.store.has_seen(item["id"]):
                continue
            item.update({
                "category": "News",
                "discovery_source": provider,
                "discovery_query": query,
                "discovery_provider": provider,
                "source_freshness": "original_timestamp_verified",
            })
            if provider != "GDELT":
                item["source_fallback"] = "google_news_rss"
            enriched = source_event(item, "news_publisher")
            await publish_source_event(enriched, self.store, self.hub)
            published_count += 1
        self.discovered += published_count
        if provider == "GDELT":
            self.primary_discovered += published_count
        else:
            self.fallback_discovered += published_count
        return published_count

    async def _search(self, query, targeted=False):
        self.last_attempt = datetime.now(timezone.utc).isoformat()
        entries = None
        provider = None

        if time.monotonic() >= self.primary_cooldown_until:
            self.primary_last_attempt = self.last_attempt
            try:
                entries = await self._fetch_gdelt(query)
                if entries:
                    provider = "GDELT"
                    self.primary_status = "ok"
                    self.primary_last_success = datetime.now(timezone.utc).isoformat()
                    self.primary_last_error = None
                    self.primary_cooldown_until = 0.0
                    self.rate_limited = False
                else:
                    self.primary_status = "empty"
                    self.primary_last_error = "GDELT returned no entries; using Google News RSS"
            except asyncio.CancelledError:
                raise
            except GDELTRateLimited as exc:
                delay = parse_retry_after(exc.retry_after, 1800)
                self.primary_status = "rate_limited"
                self.primary_last_error = "HTTP 429; primary API paused"
                self.primary_cooldown_until = time.monotonic() + delay
                self.rate_limited = True
                log.warning("GDELT HTTP 429; using Google News RSS and pausing primary API for %ss", delay)
            except Exception as exc:
                self.primary_status = "error"
                self.primary_last_error = (str(exc).strip() or type(exc).__name__)[:250]
                self.primary_cooldown_until = time.monotonic() + 900
                self.rate_limited = False
                log.warning("GDELT primary unavailable; using Google News RSS: %s", self.primary_last_error)
        else:
            self.primary_status = "cooldown"

        if provider is None:
            entries = await self._fetch_google_news(query)
            provider = "Google News RSS"

        await self._publish_entries(entries, query, provider)
        self.active_provider = provider
        self.last_success = datetime.now(timezone.utc).isoformat()
        self.last_error = None
        self.consecutive_failures = 0
        self.backoff_seconds = 60
        if targeted:
            self.targeted_searches += 1

    def _schedule_generic_backoff(self, error):
        self.consecutive_failures += 1
        self.last_attempt = datetime.now(timezone.utc).isoformat()
        self.last_error = str(error)[:300]
        delay = min(max(self.interval, self.backoff_seconds), 3600)
        self.cooldown_until = time.monotonic() + delay
        self.backoff_seconds = min(max(self.backoff_seconds * 2, 120), 3600)
        return delay

    async def run(self):
        static_index = 0
        while True:
            try:
                remaining = self.cooldown_until - time.monotonic()
                if remaining > 0:
                    await asyncio.sleep(remaining)
                    continue
                self.wakeup.clear()
                try:
                    task = self.pending.get_nowait()
                except asyncio.QueueEmpty:
                    task = None
                if task is not None:
                    try:
                        await self._search(task["query"], targeted=True)
                    finally:
                        self.pending.task_done()
                    await asyncio.sleep(self.targeted_interval)
                    continue
                if self.initial_scan_pending and self.queries:
                    self.initial_scan_pending = False
                    query = self.queries[static_index % len(self.queries)]
                    static_index += 1
                    await self._search(query)
                    continue
                try:
                    await asyncio.wait_for(self.wakeup.wait(), timeout=self.interval)
                    continue
                except asyncio.TimeoutError:
                    query = self.queries[static_index % len(self.queries)]
                    static_index += 1
                    await self._search(query)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                delay = self._schedule_generic_backoff(exc)
                log.warning("GDELT and Google News discovery failed: %s; retrying in %ss", exc, delay)

    def status(self):
        if self.last_success and self.active_provider == "GDELT":
            state = "ok"
        elif self.last_success and self.active_provider == "Google News RSS":
            state = "fallback_active"
        elif self.last_error:
            state = "error"
        else:
            state = "connecting"
        return {
            "enabled": self.enabled,
            "state": state,
            "active_provider": self.active_provider,
            "primary_provider": "GDELT DOC API",
            "primary_status": self.primary_status,
            "primary_last_attempt": self.primary_last_attempt,
            "primary_last_success": self.primary_last_success,
            "primary_last_error": self.primary_last_error,
            "primary_retry_in_seconds": max(0, round(self.primary_cooldown_until - time.monotonic())),
            "fallback_provider": "Google News RSS",
            "last_success": self.last_success,
            "last_attempt": self.last_attempt,
            "last_error": self.last_error,
            "consecutive_failures": self.consecutive_failures,
            "next_retry_in_seconds": max(0, round(self.cooldown_until - time.monotonic())),
            "discovered": self.discovered,
            "primary_discovered": self.primary_discovered,
            "fallback_discovered": self.fallback_discovered,
            "targeted_searches": self.targeted_searches,
            "pending_targeted_searches": self.pending.qsize(),
            "interval_seconds": self.interval,
            "targeted_interval_seconds": self.targeted_interval,
            "rate_limited": self.rate_limited,
            "max_age_hours": self.max_age_hours,
            "rejected_stale": self.rejected_stale,
            "rejected_undated": self.rejected_undated,
            "cooldown_seconds": max(0, round(self.cooldown_until - time.monotonic())),
        }
