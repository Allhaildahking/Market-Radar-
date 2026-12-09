"""Free GDELT discovery, with event-triggered searches for new source posts."""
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
REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=20, connect=5, sock_read=15)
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

class GDELTDiscovery:
    def __init__(self, session, store, hub, interval=None, queries=None):
        self.session, self.store, self.hub = session, store, hub
        self.interval = max(300, int(interval or os.getenv("GDELT_POLL_INTERVAL_SECONDS", "900")))
        self.targeted_interval = max(180, int(os.getenv("GDELT_TARGETED_INTERVAL_SECONDS", "180")))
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
        self.discovered = 0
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

    async def _search(self, query, targeted=False):
        self.last_attempt = datetime.now(timezone.utc).isoformat()
        params = urlencode({"query": query, "mode": "ArtList", "format": "rss", "sort": "DateDesc", "maxrecords": 30})
        async with self.session.get(BASE + "?" + params, headers={"User-Agent": "MarketRadar/1.0"},
                                       timeout=REQUEST_TIMEOUT) as response:
            if response.status == 429:
                raise GDELTRateLimited(response.headers.get("Retry-After"))
            response.raise_for_status()
            parsed = feedparser.parse(await response.read())
        for entry in reversed(parsed.entries):
            item = normalize("GDELT", entry)
            if not item or not self._fresh_for_live_feed(item) or self.store.has_seen(item["id"]):
                continue
            item.update({"category": "News", "discovery_source": "GDELT", "discovery_query": query,
                         "source_freshness": "original_timestamp_verified"})
            enriched = source_event(item, "news_publisher")
            await publish_source_event(enriched, self.store, self.hub)
            self.discovered += 1
        self.last_success = datetime.now(timezone.utc).isoformat()
        self.last_error = None
        self.rate_limited = False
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
            except GDELTRateLimited as exc:
                delay = parse_retry_after(exc.retry_after, max(self.backoff_seconds, 1800))
                self.rate_limited = True
                self.consecutive_failures += 1
                self.last_attempt = datetime.now(timezone.utc).isoformat()
                self.last_error = "HTTP 429; retrying after cooldown"
                self.cooldown_until = time.monotonic() + delay
                self.backoff_seconds = min(max(self.backoff_seconds * 2, delay * 2), 21600)
                while not self.pending.empty():
                    try:
                        self.pending.get_nowait()
                        self.pending.task_done()
                    except asyncio.QueueEmpty:
                        break
                self.wakeup.clear()
                log.warning("GDELT rate limited; pausing discovery for %ss and clearing stale targeted searches", delay)
            except Exception as exc:
                delay = self._schedule_generic_backoff(exc)
                log.warning("GDELT discovery failed: %s; retrying in %ss", exc, delay)

    def status(self):
        return {
            "enabled": self.enabled,
            "last_success": self.last_success,
            "last_attempt": self.last_attempt,
            "last_error": self.last_error,
            "consecutive_failures": self.consecutive_failures,
            "next_retry_in_seconds": max(0, round(self.cooldown_until - time.monotonic())),
            "discovered": self.discovered,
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
