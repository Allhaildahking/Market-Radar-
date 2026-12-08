"""Configurable WebSocket news adapter with bounded handoff and reconnect backoff."""
import asyncio
import json
import logging
import os
import random
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

import websockets
from websockets.exceptions import WebSocketException

from .classifier import classify, LEVELS
from .collector import published_is_fresh
from .telegram import format_alert
from .events import MarketEvent, market_event
from .intelligence import source_event
from .cross_source import publish_source_event

log = logging.getLogger("market_radar.websocket")


def load_websocket_feeds(raw: str | None = None) -> list[dict[str, Any]]:
    value = os.getenv("WEBSOCKET_FEEDS", "") if raw is None else raw
    if not value.strip():
        return []
    try:
        feeds = json.loads(value)
    except json.JSONDecodeError:
        log.error("WEBSOCKET_FEEDS is invalid JSON; leaving WebSocket adapters disabled")
        return []
    if not isinstance(feeds, list):
        log.error("WEBSOCKET_FEEDS must be a JSON array; leaving adapters disabled")
        return []
    result = []
    for feed in feeds:
        if not isinstance(feed, dict):
            continue
        name, uri = str(feed.get("name") or "").strip(), str(feed.get("url") or "").strip()
        parsed = urlsplit(uri)
        if name and parsed.scheme in {"ws", "wss"} and parsed.netloc:
            result.append({**feed, "name": name, "url": uri})
        else:
            log.warning("Ignoring invalid WebSocket feed configuration: name/url required")
    return result


def next_reconnect_delay(backoff: float, jitter: float = 0.0) -> float:
    return min(max(0.0, float(backoff)) + max(0.0, float(jitter)), 30.0)


def event_from_ws_payload(source: str, data: Any) -> MarketEvent | None:
    if not isinstance(data, dict):
        return None
    nested = data.get("data") if isinstance(data.get("data"), dict) else data
    title = str(nested.get("title") or nested.get("headline") or nested.get("text") or "").strip()
    if not title:
        return None
    url = nested.get("url") or nested.get("link") or nested.get("source_url")
    published = (nested.get("published_at") or nested.get("published") or
                 nested.get("timestamp") or nested.get("created_at"))
    summary = str(nested.get("summary") or nested.get("description") or nested.get("text") or "")[:2000]
    classification = classify(title, summary)
    return market_event(
        source=source,
        transport="ws",
        title=title[:500],
        url=str(url) if url else None,
        published_at=published,
        detected_at=datetime.now(timezone.utc),
        payload={
            "summary": summary,
            "level": classification.level,
            "score": classification.score,
            "assets": classification.assets,
            "reason": classification.reason,
            "category": nested.get("category") or "Finance",
            "source_type": nested.get("source_type") or "websocket_publisher",
            "platform": nested.get("platform"),
            "author": nested.get("author"),
        },
    )


async def run_ws_adapter(feed: dict[str, Any], queue: asyncio.Queue[MarketEvent]) -> None:
    """Reconnect forever; reset backoff only after a stable 60-second session."""
    backoff = 1.0
    name, uri = feed["name"], feed["url"]
    subscription = feed.get("subscription")
    while True:
        connected_at = None
        try:
            async with websockets.connect(
                uri, ping_interval=20, ping_timeout=10, open_timeout=10,
                close_timeout=5, max_size=1_048_576,
            ) as ws:
                connected_at = time.monotonic()
                log.info("WebSocket connected: %s", name)
                if subscription is not None:
                    await ws.send(json.dumps(subscription, separators=(",", ":")))
                async for raw in ws:
                    try:
                        data = json.loads(raw)
                        event = event_from_ws_payload(name, data)
                        if event is not None:
                            await queue.put(event)
                    except (json.JSONDecodeError, TypeError, ValueError) as exc:
                        log.debug("Skipping malformed WebSocket message from %s: %s", name, exc)
                raise OSError("WebSocket stream closed")
        except asyncio.CancelledError:
            raise
        except (WebSocketException, OSError, asyncio.TimeoutError) as exc:
            uptime = time.monotonic() - connected_at if connected_at is not None else 0
            if uptime >= 60:
                backoff = 1.0
            delay = next_reconnect_delay(backoff, random.uniform(0, 0.5))
            log.warning("WebSocket %s disconnected (%s); retrying in %.1fs", name, exc, delay)
            await asyncio.sleep(delay)
            backoff = min(backoff * 2, 30.0)
        except Exception as exc:
            uptime = time.monotonic() - connected_at if connected_at is not None else 0
            if uptime >= 60:
                backoff = 1.0
            delay = next_reconnect_delay(backoff, random.uniform(0, 0.5))
            log.exception("Unexpected WebSocket adapter failure for %s; retrying in %.1fs", name, delay)
            await asyncio.sleep(delay)
            backoff = min(backoff * 2, 30.0)


async def market_event_worker(queue: asyncio.Queue[MarketEvent], store, hub, telegram=None, min_level="MEDIUM") -> None:
    while True:
        event = await queue.get()
        try:
            default_source_type = "publisher" if event.transport == "rss" else "websocket_publisher"
            item = source_event(event.to_item(), event.payload.get("source_type") or default_source_type)
            published = await publish_source_event(item, store, hub)
            if (published is not None and event.transport == "rss" and telegram is not None
                    and not published.get("bootstrap_snapshot")
                    and published_is_fresh(published.get("published"))
                    and LEVELS.get(published.get("level", "LOW"), 0) >= LEVELS.get(min_level, 2)):
                from .storage import write_store
                await write_store(store, "enqueue_telegram_alert",
                                  published.get("id") or published.get("dedupe_key"),
                                  format_alert(published))
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Could not publish WebSocket event from %s", event.source)
        finally:
            queue.task_done()
