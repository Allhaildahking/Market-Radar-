"""Public Bluesky market-intelligence ingestion.

Uses Bluesky's public AppView search API (no RSS bridge, credentials, or paid
provider). Posts are attributed to Bluesky and retain their original createdAt
timestamp; indexedAt is never substituted for a missing publication time.
"""
import asyncio
import hashlib
import logging
import os
import time
from datetime import datetime, timezone
from urllib.parse import quote

import aiohttp

from .classifier import is_market_relevant
from .cross_source import publish_source_event
from .intelligence import source_event
from .latency import metrics
from .x_intel import attributed_statement_title

log = logging.getLogger("market_radar.bluesky")
API_HOSTS = ("https://api.bsky.app/xrpc/app.bsky.feed.searchPosts", "https://public.api.bsky.app/xrpc/app.bsky.feed.searchPosts")
DEFAULT_QUERIES = ("bitcoin", "Federal Reserve inflation", "gold XAUUSD", "crypto markets")


def _post_timestamp(post):
    value = (post.get("record") or {}).get("createdAt")
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc).isoformat()


def _post_url(post):
    uri = str(post.get("uri") or "")
    parts = uri.split("/")
    if len(parts) < 5 or parts[0] != "at:" or parts[3] != "app.bsky.feed.post":
        return ""
    handle = (post.get("author") or {}).get("handle") or parts[2]
    return f"https://bsky.app/profile/{quote(str(handle), safe='')}/post/{quote(parts[-1], safe='')}"


def normalize_bluesky_post(post):
    record = post.get("record") or {}
    text = str(record.get("text") or "").strip()
    author = post.get("author") or {}
    handle = str(author.get("handle") or "").strip()
    published = _post_timestamp(post)
    uri = str(post.get("uri") or "")
    if not text or not handle or not published or not uri:
        return None
    url = _post_url(post)
    if not url:
        return None
    digest = hashlib.sha256(uri.encode("utf-8")).hexdigest()
    return {
        "id": "bluesky:" + digest,
        "source": "Bluesky @" + handle,
        "title": attributed_statement_title(handle, text, "bluesky"),
        "summary": text[:2000],
        "link": url,
        "source_url": url,
        "published": published,
        "source_published_at": published,
        "timestamp_type": "original_post_created_at",
        "category": "Social",
        "feed_category": "social",
        "platform": "bluesky",
        "author": handle,
        "original_post_text": text,
        "source_freshness": "original_timestamp_verified",
        "verification_status": "BLUESKY_PUBLIC_POST",
    }


class BlueskyIntel:
    def __init__(self, session, store, hub, discovery=None):
        self.session, self.store, self.hub = session, store, hub
        self.discovery = discovery
        raw_queries = os.getenv("BLUESKY_SEARCH_QUERIES", "")
        self.queries = tuple(x.strip() for x in raw_queries.split("|") if x.strip()) or DEFAULT_QUERIES
        self.interval = max(30, int(os.getenv("BLUESKY_POLL_INTERVAL_SECONDS", "90")))
        self.max_age_hours = max(1, int(os.getenv("BLUESKY_MAX_AGE_HOURS", "24")))
        self.enabled = True
        self.last_success = None
        self.last_error = None
        self.published = 0
        self.rejected_stale = 0
        self.rejected_undated = 0
        self.rejected_irrelevant = 0
        self.source_health = {}
        self._seen_cycle = set()

    async def _search(self, query):
        params = {"q": query, "sort": "latest", "limit": "30"}
        timeout = aiohttp.ClientTimeout(total=15, connect=5)
        headers = {"User-Agent": "MarketRadar/1.0 (public Bluesky market intelligence)",
                   "Accept": "application/json"}
        errors = []
        for endpoint in API_HOSTS:
            try:
                async with self.session.get(endpoint, params=params, headers=headers, timeout=timeout) as response:
                    if response.status in {403, 404, 502, 503, 504}:
                        errors.append(f"{endpoint}: HTTP {response.status}")
                        continue
                    response.raise_for_status()
                    payload = await response.json(content_type=None)
                if not isinstance(payload, dict) or not isinstance(payload.get("posts"), list):
                    raise ValueError("Bluesky search returned an unexpected response")
                return payload["posts"], endpoint
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                errors.append(f"{endpoint}: {str(exc).strip() or type(exc).__name__}")
        raise RuntimeError("All Bluesky public API hosts failed: " + " | ".join(errors)[:400])

    async def run(self):
        while True:
            cycle_errors = []
            cycle_published = 0
            started = time.perf_counter()
            self._seen_cycle.clear()
            for query in self.queries:
                query_counts = {"normalized": 0, "published": 0, "duplicates": 0}
                try:
                    posts, api_host = await self._search(query)
                    self.source_health[query] = {
                        "status": "ok", "last_success": datetime.now(timezone.utc).isoformat(),
                        "api_host": api_host, "posts_returned": len(posts),
                        "published_total": self.published,
                    }
                    for post in reversed(posts):
                        item = normalize_bluesky_post(post)
                        if not item:
                            self.rejected_undated += 1
                            continue
                        query_counts["normalized"] += 1
                        published = datetime.fromisoformat(item["published"])
                        age_hours = (datetime.now(timezone.utc) - published).total_seconds() / 3600
                        if age_hours < -1 or age_hours > self.max_age_hours:
                            self.rejected_stale += 1
                            continue
                        if not is_market_relevant(item["title"], item["summary"]):
                            self.rejected_irrelevant += 1
                            continue
                        if item["id"] in self._seen_cycle or self.store.has_seen(item["id"]):
                            query_counts["duplicates"] += 1
                            continue
                        self._seen_cycle.add(item["id"])
                        event = source_event(item, "bluesky_market_commentary")
                        event.update({
                            "platform": "bluesky",
                            "account_class": "public_social_post",
                            "verification_status": "BLUESKY_PUBLIC_POST",
                            "source_timestamp": item["published"],
                            "source_freshness": "original_timestamp_verified",
                        })
                        await publish_source_event(event, self.store, self.hub)
                        if self.discovery:
                            self.discovery.enqueue(event)
                        self.published += 1
                        cycle_published += 1
                        query_counts["published"] += 1
                    self.source_health[query] = {
                        "status": "ok", "last_success": datetime.now(timezone.utc).isoformat(),
                        "api_host": api_host, "posts_returned": len(posts),
                        **query_counts, "published_total": self.published,
                    }
                    log.info(
                        "Bluesky query complete: query=%r host=%s returned=%d normalized=%d published=%d duplicates=%d",
                        query, api_host, len(posts), query_counts["normalized"],
                        query_counts["published"], query_counts["duplicates"],
                    )
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    error = str(exc).strip() or type(exc).__name__
                    cycle_errors.append(f"{query}: {error[:180]}")
                    self.source_health[query] = {"status": "error", "last_error": error[:180]}
                    log.warning("Bluesky search %r failed: %s", query, error)
            elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
            self.last_success = datetime.now(timezone.utc).isoformat() if not cycle_errors else self.last_success
            self.last_error = "; ".join(cycle_errors)[:300] if cycle_errors else None
            log.info(
                "Bluesky search cycle complete: queries=%d published_total=%d published_this_cycle=%d errors=%d duration_ms=%.2f",
                len(self.queries), self.published, cycle_published,
                len(cycle_errors), elapsed_ms,
            )
            metrics.record("bluesky_search_cycle", elapsed_ms)
            await asyncio.sleep(self.interval)

    def status(self):
        successful = any(value.get("status") == "ok" for value in self.source_health.values())
        failed = any(value.get("status") == "error" for value in self.source_health.values())
        return {
            "enabled": self.enabled,
            "state": "error" if failed and not successful else "degraded" if failed else "connected" if successful else "connecting",
            "platform": "bluesky",
            "provider": "Bluesky public AppView API",
            "authentication_required": False,
            "queries": list(self.queries),
            "interval_seconds": self.interval,
            "max_age_hours": self.max_age_hours,
            "last_success": self.last_success,
            "last_error": self.last_error,
            "published": self.published,
            "rejected_stale": self.rejected_stale,
            "rejected_undated": self.rejected_undated,
            "rejected_irrelevant": self.rejected_irrelevant,
            "source_health": self.source_health,
            "configuration_message": "Market posts are collected from Bluesky's public API; this is not an X feed.",
        }
