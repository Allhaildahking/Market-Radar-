"""Polite scraper for public official announcement index and detail pages.

Only same-domain, publicly accessible pages are fetched. No login, captcha,
or access-control bypass is attempted. New links are published only after
their official detail page yields a usable publication timestamp.
"""
import asyncio
import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from time import gmtime
from urllib.parse import urljoin, urlparse

import aiohttp
from bs4 import BeautifulSoup

from .collector import normalize, clean_text, published_is_fresh
from .cross_source import publish_source_event
from .intelligence import source_event
from .latency import metrics
from .storage import write_store

log = logging.getLogger("market_radar.public_scraper")

SOURCES = (
    {
        "name": "U.S. CFTC",
        "url": "https://www.cftc.gov/PressRoom/PressReleases",
        "path": re.compile(r"/PressRoom/PressReleases/[^/?#]+", re.I),
    },
    {
        "name": "Federal Reserve",
        "url": "https://www.federalreserve.gov/newsevents/pressreleases.htm",
        "path": re.compile(r"/newsevents/pressreleases/[^/?#]+\.htm", re.I),
    },
    {
        "name": "European Central Bank",
        "url": "https://www.ecb.europa.eu/press/pr/html/index.en.html",
        "path": re.compile(r"/press/pr/date/[^/?#]+", re.I),
    },
)


def extract_announcements(html, page_url, source):
    soup = BeautifulSoup(html or "", "html.parser")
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


def _parse_published(value):
    if not value:
        return None
    value = str(value).strip()
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        pass
    try:
        parsed = parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def parse_announcement_detail(html, page_url, fallback_title=""):
    """Extract publisher metadata and readable article text from a detail page."""
    soup = BeautifulSoup(html or "", "html.parser")
    page_title = ""
    for selector in ('meta[property="og:title"]', 'meta[name="twitter:title"]'):
        node = soup.select_one(selector)
        if node and node.get("content"):
            page_title = clean_text(node["content"], 350)
            break
    if not page_title:
        heading = soup.find("h1")
        page_title = clean_text(heading.get_text(" ", strip=True), 350) if heading else clean_text(fallback_title, 350)

    date_value = None
    date_selectors = (
        'meta[property="article:published_time"]',
        'meta[property="og:published_time"]',
        'meta[name="date"]',
        'meta[name="pubdate"]',
        'meta[name="publish-date"]',
        'meta[name="DC.date"]',
        'meta[itemprop="datePublished"]',
        'time[datetime]',
    )
    for selector in date_selectors:
        node = soup.select_one(selector)
        if node:
            date_value = node.get("content") or node.get("datetime") or node.get_text(" ", strip=True)
            if date_value:
                break

    if not date_value:
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                payload = json.loads(script.string or script.get_text())
            except (TypeError, ValueError):
                continue
            candidates = payload if isinstance(payload, list) else [payload]
            for candidate in candidates:
                if not isinstance(candidate, dict):
                    continue
                graph = candidate.get("@graph", [])
                if isinstance(graph, list):
                    candidates.extend(node for node in graph if isinstance(node, dict))
                date_value = candidate.get("datePublished") or candidate.get("dateCreated")
                if date_value:
                    break
            if date_value:
                break

    published = _parse_published(date_value)
    for node in soup(["script", "style", "nav", "footer", "header", "noscript"]):
        node.decompose()
    article = soup.find("article") or soup.find("main") or soup.body or soup
    summary = clean_text(article.get_text(" ", strip=True), 5000)
    return {
        "title": page_title or clean_text(fallback_title, 350),
        "published": published.isoformat() if published else None,
        "summary": summary,
        "url": page_url,
    }


class PublicAnnouncementScraper:
    def __init__(self, session, store, hub, interval=None):
        self.session, self.store, self.hub = session, store, hub
        self.interval = max(30, int(interval or os.getenv("PUBLIC_SCRAPE_INTERVAL_SECONDS", "60")))
        self.timeout = aiohttp.ClientTimeout(total=20)
        self.enabled = True
        self.last_success = None
        self.last_error = None
        self.published = 0
        self.source_status = {}
        self.bootstrapped = set()

    async def _get_html(self, url, headers=None):
        async with self.session.get(
            url,
            headers=headers or {"User-Agent": "MarketRadar/1.0 (public official announcement monitor; low-rate)"},
            timeout=self.timeout,
        ) as response:
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "").lower()
            if "text/html" not in content_type and "application/xhtml" not in content_type:
                raise ValueError("detail page did not return HTML")
            return await response.text(errors="replace")

    async def _process_new_announcement(self, source, announcement):
        name = source["name"]
        item = normalize(name, {
            "title": announcement["title"],
            "link": announcement["link"],
            "summary": "Official announcement detail pending verification.",
        })
        if not item or self.store.has_seen(item["id"]):
            return "duplicate"

        detail_html = await self._get_html(announcement["link"])
        detail = parse_announcement_detail(detail_html, announcement["link"], announcement["title"])
        if not detail.get("published"):
            item.update({
                "title": detail["title"] or item["title"],
                "summary": detail["summary"] or item["summary"],
                "historical_seed": True,
                "publication_time_status": "MISSING_ON_OFFICIAL_PAGE",
                "verification_status": "OFFICIAL_PAGE_FETCHED_PUBLICATION_TIME_MISSING",
            })
            await write_store(self.store, "save_item", item)
            return "undated"

        item = normalize(name, {
            "title": detail["title"] or announcement["title"],
            "link": announcement["link"],
            "summary": detail["summary"],
            "published": detail["published"],
            "published_parsed": gmtime(_parse_published(detail["published"]).timestamp()),
        })
        if not item:
            return "invalid"
        item.update({
            "source_url": announcement["link"],
            "category": "Business" if name == "U.S. CFTC" else "Macro",
            "feed_category": "regulator",
            "official_detail_fetched": True,
            "publication_time_status": "PUBLISHER_TIMESTAMP",
            "verification_status": "OFFICIAL_PUBLISHER_PAGE",
        })
        if not published_is_fresh(item.get("published"), max_age_hours=24):
            item["historical_seed"] = True
            item["stale_archive"] = True
            await write_store(self.store, "save_item", item)
            return "stale"

        event = source_event(item, "official_announcement")
        event["verification_status"] = "OFFICIAL_PUBLISHER_PAGE"
        event["is_original_source"] = True
        await publish_source_event(event, self.store, self.hub)
        self.published += 1
        return "published"

    async def poll_source(self, source):
        name, url = source["name"], source["url"]
        source_key = "scrape:" + name
        headers = self.store.source_headers(source_key)
        headers["User-Agent"] = "MarketRadar/1.0 (public official announcement index monitor; low-rate)"
        started = time.perf_counter()
        try:
            async with self.session.get(url, headers=headers, timeout=self.timeout) as response:
                if response.status == 304:
                    await write_store(self.store, "update_source", source_key, success=True)
                    self.source_status[name] = {"status": "unchanged", "last_ms": round((time.perf_counter()-started)*1000, 2)}
                    return
                response.raise_for_status()
                content_type = response.headers.get("Content-Type", "").lower()
                if "text/html" not in content_type and "application/xhtml" not in content_type:
                    raise ValueError("index did not return HTML")
                html = await response.text(errors="replace")
                await write_store(
                    self.store, "update_source", source_key, etag=response.headers.get("ETag"),
                    modified=response.headers.get("Last-Modified"), success=True,
                )

            announcements = extract_announcements(html, url, source)
            counts = {"published": 0, "stale": 0, "undated": 0, "duplicate": 0, "invalid": 0, "errors": 0}
            if name not in self.bootstrapped:
                seeded = 0
                for announcement in announcements:
                    item = normalize(name, {
                        "title": announcement["title"], "link": announcement["link"],
                        "summary": "Existing listing captured during initial official-source bootstrap.",
                    })
                    if item and not self.store.has_seen(item["id"]):
                        item.update({"historical_seed": True, "category": "Business" if name == "U.S. CFTC" else "Macro", "publication_time_status": "NOT_FETCHED_BOOTSTRAP"})
                        await write_store(self.store, "save_item", item)
                        seeded += 1
                self.bootstrapped.add(name)
                log.info("Seeded %d existing index entries from %s without generating startup alerts", seeded, name)
                status = "seeded"
            else:
                # Newest-first listing order is preserved; cap work to avoid hammering
                # an official site if its index unexpectedly expands.
                for announcement in reversed(announcements[-20:]):
                    candidate = normalize(name, {"title": announcement["title"], "link": announcement["link"], "summary": ""})
                    if not candidate or self.store.has_seen(candidate["id"]):
                        continue
                    try:
                        result = await self._process_new_announcement(source, announcement)
                        counts[result] = counts.get(result, 0) + 1
                    except asyncio.CancelledError:
                        raise
                    except Exception as detail_error:
                        counts["errors"] += 1
                        log.warning("Official detail fetch failed for %s: %s", announcement["link"], str(detail_error)[:180])
                status = "ok"

            elapsed = (time.perf_counter() - started) * 1000
            metrics.record("public_announcement_scrape", elapsed)
            self.source_status[name] = {
                "status": status, "last_ms": round(elapsed, 2),
                "links_seen": len(announcements), **counts,
            }
            self.last_success = datetime.now(timezone.utc).isoformat()
            self.last_error = None
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.last_error = str(exc)[:300]
            await write_store(self.store, "update_source", source_key, error=self.last_error)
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
            "enabled": self.enabled, "interval_seconds": self.interval,
            "sources": self.source_status, "last_success": self.last_success,
            "last_error": self.last_error, "published": self.published,
        }
