"""Polite scraper for public official announcement index pages.

It reads only publicly accessible listing pages, respects conditional HTTP caching,
uses a conservative poll interval, and never attempts login/captcha/access-control bypass.
"""
import asyncio
import logging
import os
import re
import time
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

import aiohttp
from bs4 import BeautifulSoup

from .collector import normalize
from .cross_source import publish_source_event
from .intelligence import source_event
from .latency import metrics

log = logging.getLogger("market_radar.public_scraper")

# Public announcement indexes, not user timelines or gated content.
SOURCES = (
    {
        "name": "Federal Reserve",
        "url": "https://www.federalreserve.gov/newsevents/pressreleases.htm",
        "path": re.compile(r"/newsevents/pressreleases/[^/]+\.htm$", re.I),
    },
    {
        "name": "U.S. SEC",
        "url": "https://www.sec.gov/newsroom/press-releases",
        "path": re.compile(r"/newsroom/press-releases/[^/?#]+", re.I),
    },
    {
        "name": "U.S. CFTC",
        "url": "https://www.cftc.gov/PressRoom/PressReleases",
        "path": re.compile(r"/PressRoom/PressReleases/[^/?#]+", re.I),
    },
    {
        "name": "European Central Bank",
        "url": "https://www.ecb.europa.eu/press/pr/html/index.en.html",
        "path": re.compile(r"/press/pr/date/[^/?#]+", re.I),
    },
)

def extract_announcements(html, page_url, source):
    soup = BeautifulSoup(html, "html.parser")
    base_host = urlparse(page_url).netloc.lower()
    found, seen = [], set()
    for anchor in soup.find_all("a", href=True):
        title = " ".join(anchor.get_text(" ", strip=True).split())
        href = urljoin(page_url, anchor["href"])
        parsed = urlparse(href)
        if parsed.scheme not in {"http", "https"} or parsed.netloc.lower() != base_host:
            continue
        if not source["path"].search(parsed.path):
            continue
        if len(title) < 18 or len(title) > 350 or href in seen:
            continue
        if title.lower() in {"read more", "learn more", "more"}:
            continue
        seen.add(href)
        found.append({"title": title, "link": href})
    return found

class PublicAnnouncementScraper:
    def __init__(self, session, store, hub, interval=None):
        self.session, self.store, self.hub = session, store, hub
        self.interval = max(30, int(interval or os.getenv("PUBLIC_SCRAPE_INTERVAL_SECONDS", "60")))
        self.timeout = aiohttp.ClientTimeout(total=15)
        self.enabled = True
        self.last_success = None
        self.last_error = None
        self.published = 0
        self.source_status = {}
        self.bootstrapped = set()

    async def poll_source(self, source):
        name, url = source["name"], source["url"]
        headers = self.store.source_headers("scrape:" + name)
        headers["User-Agent"] = "MarketRadar/1.0 (public announcement index monitor; low-rate)"
        started = time.perf_counter()
        try:
            async with self.session.get(url, headers=headers, timeout=self.timeout) as response:
                if response.status == 304:
                    self.store.update_source("scrape:" + name, success=True)
                    self.source_status[name] = {"status": "unchanged", "last_ms": round((time.perf_counter()-started)*1000, 2)}
                    return
                response.raise_for_status()
                if "text/html" not in response.headers.get("Content-Type", "").lower():
                    raise ValueError("source did not return HTML")
                html = await response.text(errors="replace")
                self.store.update_source(
                    "scrape:" + name,
                    etag=response.headers.get("ETag"),
                    modified=response.headers.get("Last-Modified"),
                    success=True,
                )
            announcements = extract_announcements(html, url, source)
            if name not in self.bootstrapped:
                seeded = 0
                for announcement in announcements:
                    item = normalize(name, {
                        "title": announcement["title"],
                        "link": announcement["link"],
                        "summary": "Historical listing seed from the official " + name + " website.",
                    })
                    if item and not self.store.has_seen(item["id"]):
                        item["historical_seed"] = True
                        item["category"] = "Macro"
                        self.store.save_item(item)
                        seeded += 1
                self.bootstrapped.add(name)
                log.info("Seeded %d existing announcements from %s without raising breaking alerts", seeded, name)
                elapsed = (time.perf_counter() - started) * 1000
                metrics.record("public_announcement_scrape", elapsed)
                self.source_status[name] = {"status": "seeded", "last_ms": round(elapsed, 2), "links_seen": len(announcements), "seeded": seeded}
                self.last_success = datetime.now(timezone.utc).isoformat()
                self.last_error = None
                return
            for announcement in reversed(announcements):
                item = normalize(name, {
                    "title": announcement["title"],
                    "link": announcement["link"],
                    "summary": "Announcement published on the official " + name + " website.",
                })
                if not item or self.store.has_seen(item["id"]):
                    continue
                item.update({
                    "category": "Macro",
                    "platform": "official_web",
                    "account_class": "official_primary_publisher",
                    "priority_source": True,
                    "verification_status": "SOURCE_PUBLISHED_ON_OFFICIAL_DOMAIN",
                })
                event = source_event(item, "official_primary_publisher")
                await publish_source_event(event, self.store, self.hub)
                self.published += 1
            elapsed = (time.perf_counter() - started) * 1000
            metrics.record("public_announcement_scrape", elapsed)
            self.source_status[name] = {"status": "ok", "last_ms": round(elapsed, 2), "links_seen": len(announcements)}
            self.last_success = datetime.now(timezone.utc).isoformat()
            self.last_error = None
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.last_error = str(exc)[:300]
            self.store.update_source("scrape:" + name, error=self.last_error)
            self.source_status[name] = {"status": "error", "error": self.last_error}
            log.warning("Public source scraper %s failed: %s", name, exc)

    async def run(self):
        log.info("Public announcement scraper starting for %d official sources; interval=%ss", len(SOURCES), self.interval)
        while True:
            for source in SOURCES:
                await self.poll_source(source)
                await asyncio.sleep(1)
            await asyncio.sleep(self.interval)

    def status(self):
        return {
            "enabled": self.enabled,
            "interval_seconds": self.interval,
            "sources": self.source_status,
            "last_success": self.last_success,
            "last_error": self.last_error,
            "published": self.published,
        }
