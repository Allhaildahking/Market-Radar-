"""Optional low-latency third-party news providers.

GNews is opt-in. Its free plan is delayed and non-commercial; paid plans provide
real-time article availability. Keep API keys server-side.
"""
import asyncio
import logging
import os
import time
from datetime import datetime, timedelta, timezone

import aiohttp

from .collector import normalize, published_is_fresh, display_category, retry_after_seconds
from .intelligence import source_event
from .cross_source import publish_source_event
from .latency import metrics

log = logging.getLogger("market_radar.providers")

GNEWS_URL = "https://gnews.io/api/v4/top-headlines"
DEFAULT_QUERY = (
    "markets OR economy OR central bank OR inflation OR oil OR sanctions "
    "OR bitcoin OR crypto OR stocks OR tariffs OR war"
)


def seconds_until_utc_quota_reset(now=None):
    current = now or datetime.now(timezone.utc)
    next_reset = (current + timedelta(days=1)).replace(hour=0, minute=0, second=30, microsecond=0)
    return max(60, int((next_reset - current).total_seconds()))


def normalize_gnews_article(article):
    """Convert a GNews article into the common story contract without copying full text."""
    if not isinstance(article, dict):
        return None
    title = str(article.get("title") or "").strip()
    url = str(article.get("url") or "").strip()
    source = article.get("source") if isinstance(article.get("source"), dict) else {}
    publisher = str(source.get("name") or "GNews").strip()
    published_at = str(article.get("publishedAt") or "").strip()
    if not title or not url or not published_at:
        return None
    try:
        parsed = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return None
        parsed = parsed.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None
    entry = {
        "title": title,
        "link": url,
        "summary": str(article.get("description") or "").strip(),
        "author": publisher,
        "published": parsed.isoformat(),
        "published_parsed": parsed.utctimetuple(),
    }
    item = normalize(publisher, entry, transport="gnews_api", is_original_source=False)
    if not item:
        return None
    item.update({
        "source_url": url,
        "source_timestamp": parsed.isoformat(),
        "discovery_layer": "aggregator",
        "discovery_provider": "GNews",
        "publication_time_type": "provider_reported",
        "is_original_source": False,
        "provider_article_id": str(article.get("id") or ""),
        "image_url": article.get("image"),
    })
    return item


async def gnews_worker(session, store, hub):
    """Poll GNews below the configured daily request budget, with bounded backoff."""
    api_key = os.getenv("GNEWS_API_KEY", "").strip()
    if not api_key:
        log.info("GNews provider is not configured")
        return
    interval = max(90, int(os.getenv("GNEWS_POLL_INTERVAL_SECONDS", "1000")))
    max_articles = max(1, min(25, int(os.getenv("GNEWS_MAX_ARTICLES", "10"))))
    category = os.getenv("GNEWS_CATEGORY", "general").strip() or "general"
    query = os.getenv("GNEWS_QUERY", DEFAULT_QUERY).strip()[:200]
    timeout = aiohttp.ClientTimeout(total=10)
    failures = 0
    while True:
        started = time.perf_counter()
        try:
            params = {
                "apikey": api_key,
                "category": category,
                "lang": "en",
                "max": max_articles,
                "q": query,
            }
            async with session.get(GNEWS_URL, params=params, timeout=timeout) as response:
                if response.status == 403:
                    # GNews uses 403 for exhausted daily quota on its free plan.
                    failures = min(failures + 1, 6)
                    delay = seconds_until_utc_quota_reset()
                    log.warning("GNews quota/access limit returned HTTP 403; pausing until the next UTC quota reset (%ss)", delay)
                    response.release()
                    await asyncio.sleep(delay)
                    continue
                if response.status == 429:
                    failures = min(failures + 1, 6)
                    delay = retry_after_seconds(response.headers.get("Retry-After"), fallback=120, minimum=60, maximum=3600)
                    log.warning("GNews rate limit returned HTTP 429; pausing for %ss", delay)
                    response.release()
                    await asyncio.sleep(delay)
                    continue
                response.raise_for_status()
                payload = await response.json(content_type=None)
            failures = 0
            articles = payload.get("articles") if isinstance(payload, dict) else None
            for article in articles or []:
                item = normalize_gnews_article(article)
                if not item or not published_is_fresh(item.get("published"), max_age_hours=24):
                    continue
                if store.has_seen(item["id"]):
                    continue
                item["category"] = display_category({"category": "world_news"}, item.get("assets"))
                item["feed_category"] = "gnews_discovery"
                event = source_event(item, "gnews_discovery")
                await publish_source_event(event, store, hub)
            metrics.record("gnews_fetch_normalize_publish", (time.perf_counter() - started) * 1000)
        except asyncio.CancelledError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, TypeError) as exc:
            failures = min(failures + 1, 6)
            delay = min(1800, max(60, interval * (2 ** min(failures - 1, 3))))
            safe_error = f"HTTP {exc.status}" if isinstance(exc, aiohttp.ClientResponseError) else type(exc).__name__
            log.warning("GNews request failed (%s); retrying in %ss", safe_error, delay)
            await asyncio.sleep(delay)
            continue
        except Exception as exc:
            log.error("Unexpected GNews provider failure (%s)", type(exc).__name__)
            failures = min(failures + 1, 6)
            await asyncio.sleep(min(1800, interval * (2 ** min(failures - 1, 3))))
            continue
        await asyncio.sleep(interval)
