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
YAHOO_FINANCE_BASE = "https://feeds.finance.yahoo.com/rss/2.0/headline"
PUBLISHER_RSS_FEEDS = [
    ("BBC Business", "https://feeds.bbci.co.uk/news/business/rss.xml"),
    ("CNBC Economy", "https://www.cnbc.com/id/10001147/device/rss/rss.html"),
    ("The Guardian Business", "https://www.theguardian.com/business/rss"),
]
REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=35, connect=8, sock_read=25)
GOOGLE_TIMEOUT = aiohttp.ClientTimeout(total=20, connect=6, sock_read=15)
YAHOO_TIMEOUT = aiohttp.ClientTimeout(total=15, connect=5, sock_read=10)
PUBLISHER_TIMEOUT = aiohttp.ClientTimeout(total=12, connect=4, sock_read=8)
STOP = {"the","and","for","with","from","that","this","after","before","says","said","into","over","will","has","have","are","was","were","its","new","today","about"}


class GDELTRateLimited(Exception):
    def __init__(self, retry_after=None):
        super().__init__("GDELT rate limit reached")
        self.retry_after = retry_after


class FallbackRateLimited(Exception):
    def __init__(self, provider, retry_after=None):
        super().__init__(f"{provider} fallback rate limit reached")
        self.provider = provider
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


def yahoo_finance_url(query):
    text = str(query or "").lower()
    symbols = []
    if any(term in text for term in ("bitcoin", "btc", "ethereum", "eth", "crypto")):
        symbols.extend(["BTC-USD", "ETH-USD"])
    if "gold" in text or "xau" in text:
        symbols.append("GC=F")
    if any(term in text for term in ("forex", "foreign exchange", "dollar", "currency", "usd")):
        symbols.extend(["DX-Y.NYB", "EURUSD=X", "JPY=X"])
    if any(term in text for term in ("oil", "crude", "opec")):
        symbols.extend(["CL=F", "BZ=F"])
    if any(term in text for term in ("federal reserve", "inflation", "interest rate", "rates", "fed")):
        symbols.extend(["DX-Y.NYB", "TLT"])
    if not symbols:
        symbols = ["BTC-USD", "ETH-USD", "GC=F", "DX-Y.NYB"]
    symbols = list(dict.fromkeys(symbols))
    return YAHOO_FINANCE_BASE + "?" + urlencode({
        "s": ",".join(symbols), "region": "US", "lang": "en-US",
    })


def entry_source(entry, provider):
    publisher = entry.get("source")
    if isinstance(publisher, dict):
        publisher = publisher.get("title")
    return str(publisher or provider).strip()


def publisher_rss_entries(entries, source, query):
    terms = [
        word.lower()
        for word in re.findall(r"[A-Za-z0-9]{3,}", str(query or ""))
        if word.lower() not in STOP and len(word) >= 3
    ]
    output = []
    for entry in entries or []:
        title = str(entry.get("title") or "")
        summary = str(entry.get("summary") or entry.get("description") or "")
        haystack = (title + " " + summary).lower()
        if terms and not any(term in haystack for term in terms):
            continue
        enriched = dict(entry)
        enriched["source"] = {"title": source}
        output.append(enriched)
    return output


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
        # A rate-limited fallback must not be retried for every search query.
        # Keep independent provider cooldowns so Yahoo/publisher RSS can still
        # serve traffic while Google News is cooling down.
        self.fallback_cooldowns = {}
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
            if response.status == 429:
                raise FallbackRateLimited("Google News RSS", response.headers.get("Retry-After"))
            response.raise_for_status()
            body = await response.read()
        entries = google_news_entries(body)
        if not entries:
            raise ValueError("Google News RSS returned no entries")
        return entries

    async def _fetch_yahoo_finance(self, query):
        async with self.session.get(
            yahoo_finance_url(query),
            headers={"User-Agent": "MarketRadar/1.0", "Accept": "application/rss+xml, application/xml"},
            timeout=YAHOO_TIMEOUT,
        ) as response:
            if response.status == 429:
                raise FallbackRateLimited("Yahoo Finance RSS", response.headers.get("Retry-After"))
            response.raise_for_status()
            body = await response.read()
        entries = feedparser.parse(body).entries
        if not entries:
            raise ValueError("Yahoo Finance RSS returned no entries")
        return entries

    async def _fetch_publisher_rss(self, query):
        collected = []
        errors = []
        for source_name, url in PUBLISHER_RSS_FEEDS:
            try:
                async with self.session.get(
                    url,
                    headers={"User-Agent": "MarketRadar/1.0", "Accept": "application/rss+xml, application/xml"},
                    timeout=PUBLISHER_TIMEOUT,
                ) as response:
                    if response.status == 429:
                        raise FallbackRateLimited("Publisher RSS", response.headers.get("Retry-After"))
                    response.raise_for_status()
                    body = await response.read()
                entries = publisher_rss_entries(feedparser.parse(body).entries, source_name, query)
                collected.extend(entries)
                if len(collected) >= 20:
                    break
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                errors.append(f"{source_name}: {str(exc)[:100]}")
                log.warning("Publisher RSS fallback %s failed: %s", source_name, str(exc)[:160])
        if not collected:
            detail = "; ".join(errors) or "no matching recent headlines"
            raise ValueError(f"Public publisher RSS fallback returned no matching entries ({detail})")
        return collected

    async def _publish_entries(self, entries, query, provider):
        published_count = 0
        for entry in reversed(entries):
            source = entry_source(entry, provider)
            transport = {
                "GDELT": "gdelt",
                "Google News RSS": "google_news_rss",
                "Yahoo Finance RSS": "yahoo_finance_rss",
                "Publisher RSS": "publisher_rss",
            }.get(provider, "rss")
            item = normalize(source, entry, transport=transport)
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
                item["source_fallback"] = transport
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
            fallback_chain = [
                ("Google News RSS", self._fetch_google_news),
                ("Yahoo Finance RSS", self._fetch_yahoo_finance),
                ("Publisher RSS", self._fetch_publisher_rss),
            ]
            fallback_errors = []
            for fallback_name, fetcher in fallback_chain:
                cooldown_until = self.fallback_cooldowns.get(fallback_name, 0.0)
                if cooldown_until > time.monotonic():
                    fallback_errors.append(
                        f"{fallback_name}: cooling down for {round(cooldown_until - time.monotonic())}s"
                    )
                    continue
                try:
                    entries = await fetcher(query)
                    provider = fallback_name
                    self.fallback_cooldowns.pop(fallback_name, None)
                    break
                except asyncio.CancelledError:
                    raise
                except FallbackRateLimited as exc:
                    delay = parse_retry_after(exc.retry_after, 1800)
                    self.fallback_cooldowns[exc.provider] = time.monotonic() + delay
                    fallback_errors.append(f"{fallback_name}: HTTP 429; paused {delay}s")
                    log.warning("%s fallback rate-limited; pausing for %ss", fallback_name, delay)
                except Exception as exc:
                    fallback_errors.append(f"{fallback_name}: {str(exc)[:120]}")
                    log.warning("%s fallback unavailable: %s", fallback_name, str(exc)[:160])
            if provider is None:
                raise RuntimeError("All free RSS fallbacks failed: " + "; ".join(fallback_errors))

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
        elif self.last_success and self.active_provider != "GDELT":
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
            "fallback_provider": "Google News RSS → Yahoo Finance RSS → public publisher RSS",
            "fallback_cooldowns": {
                name: max(0, round(until - time.monotonic()))
                for name, until in self.fallback_cooldowns.items()
            },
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
