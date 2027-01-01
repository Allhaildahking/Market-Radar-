import asyncio
import hashlib
import ipaddress
import json
import os
import secrets
import time
from collections import OrderedDict
from threading import RLock
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse
from aiohttp import web
from .classifier import classify, apply_event_evolution_score
from .story_analysis import analyze_story
from .cross_source import publish_source_event
from .intelligence import source_event
from .latency import metrics
from .events import build_dedupe_key
from .calendar import is_valid_calendar_event

_ALLOWED = [v.strip().rstrip("/") for v in os.getenv(
    "MARKET_RADAR_CORS_ORIGINS",
    "https://market-radar-web.onrender.com,http://localhost:3000,http://127.0.0.1:3000"
).split(",") if v.strip() and v.strip() != "*"]

_PROCESS_STARTED_AT = datetime.now(timezone.utc)
_PROCESS_STARTED_MONOTONIC = time.monotonic()
_NEWS_CACHE_TASK = web.AppKey("news_cache_task", asyncio.Task)
_NEWS_ENRICHMENT_CACHE = OrderedDict()
_NEWS_ENRICHMENT_CACHE_LOCK = RLock()
_NEWS_ENRICHMENT_CACHE_MAX = 2500

def _news_publication_epoch(item):
    """Sort by the publisher's original publication time, not arrival/update time."""
    # Prefer the publisher timestamp, but fall back if it is malformed.
    for value in (item.get("source_timestamp"), item.get("published")):
        if not value:
            continue
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.timestamp()
        except (TypeError, ValueError, OverflowError):
            continue
    return float("-inf")


def _origin_allowed(origin):
    return not origin or origin.rstrip("/") in _ALLOWED


def _add_security_headers(response, request=None):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if request is not None:
        forwarded = request.headers.get("X-Forwarded-Proto", "").split(",", 1)[0].strip().lower()
        if request.scheme == "https" or forwarded == "https":
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response


def clean_ingest_text(value, max_length, multiline=False):
    """Strip control characters and bound untrusted webhook text."""
    raw = value if isinstance(value, str) else ""
    allowed = "\n\t" if multiline else ""
    cleaned = "".join(
        char for char in raw
        if char in allowed or (ord(char) >= 32 and ord(char) != 127)
    )
    return cleaned.strip()[:max_length]


def valid_public_http_url(value):
    """Accept public HTTP(S) links only; webhook URLs are never fetched server-side."""
    try:
        parsed = urlparse(str(value or "").strip())
        host = (parsed.hostname or "").rstrip(".").lower()
        if (
            parsed.scheme.lower() not in {"http", "https"}
            or not host
            or parsed.username is not None
            or parsed.password is not None
            or parsed.port not in (None, 80, 443)
            or host in {"localhost", "localhost.localdomain"}
            or host.endswith((".localhost", ".local", ".internal", ".test", ".invalid"))
        ):
            return False
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            return True
        return address.is_global
    except (TypeError, ValueError):
        return False


def normalize_ingest_timestamp(value, now=None):
    """Validate a timezone-aware publication timestamp and bound its age."""
    if value is None or not str(value).strip():
        return None
    try:
        parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return None
        parsed = parsed.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    if parsed > current + timedelta(minutes=10) or parsed < current - timedelta(days=365):
        return None
    return parsed.isoformat()


@web.middleware
async def cors_middleware(request, handler):
    origin = request.headers.get("Origin", "")
    if not _origin_allowed(origin):
        return _add_security_headers(web.json_response({"error": "origin not allowed"}, status=403), request)
    if request.method == "OPTIONS":
        response = web.Response(status=204)
    else:
        token = os.getenv("MARKET_RADAR_READ_TOKEN", "").strip()
        if token and request.method == "GET" and request.path.startswith("/api/"):
            auth = request.headers.get("Authorization", "")
            if not secrets.compare_digest(auth, "Bearer " + token):
                return _add_security_headers(web.json_response({"error": "unauthorized"}, status=401), request)
        response = await handler(request)
    if origin:
        response.headers["Access-Control-Allow-Origin"] = origin.rstrip("/")
        response.headers["Vary"] = "Origin"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, Last-Event-ID, Cache-Control, Authorization"
        response.headers["Access-Control-Max-Age"] = "600"
    return _add_security_headers(response, request)

def build_app(hub, store, collector, xintel, gdelt=None, scraper=None):
    app = web.Application(middlewares=[cors_middleware], client_max_size=256 * 1024)

    async def cors_prepare(request, response):
        # SSE calls response.prepare() inside its handler, before middleware returns.
        # Attach the exact allowlisted origin at aiohttp's pre-headers hook.
        origin = request.headers.get("Origin", "")
        if origin and _origin_allowed(origin):
            response.headers["Access-Control-Allow-Origin"] = origin.rstrip("/")
            response.headers["Vary"] = "Origin"
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
            response.headers["Access-Control-Allow-Headers"] = "Content-Type, Last-Event-ID, Cache-Control, Authorization"
            response.headers["Access-Control-Max-Age"] = "600"
        _add_security_headers(response, request)

    app.on_response_prepare.append(cors_prepare)

    async def root(_):
        return web.json_response({"service": "market-radar-api", "status": "ok", "health": "/health"})

    async def health(_):
        calendar_sources = getattr(hub, "calendar_sources", {})
        calendar_healthy = any(item.get("status") == "ok" and item.get("events", 0) > 0 for item in calendar_sources.values())
        calendar_degraded = not calendar_healthy
        critical_sources = {"US BLS Employment Situation", "US BLS Principal Economic Indicators"}
        degraded_sources = [name for name in critical_sources if collector.source_health.get(name, {}).get("status") != "ok"]
        gdelt_state = gdelt.status() if gdelt else {"enabled": False}
        bluesky_state = xintel.status()
        x_state = {
            "enabled": False, "state": "disabled", "platform": "x",
            "provider": None, "authentication_required": True,
            "configuration_message": "No permitted X provider is configured. Market Radar uses Bluesky public search instead; it is not an X feed.",
        }
        bls_employment_state = collector.source_health.get("BLS Employment Time Series", {"status": "not_started"})
        fred_state = collector.source_health.get("FRED Employment CSV", {"status": "not_started"})
        employment_fallback_ok = bls_employment_state.get("status") == "ok" or fred_state.get("status") in {"ok", "standby"}
        degraded_components = []
        market_context_health = getattr(hub, "market_context_health", {}) or {}
        if market_context_health.get("state") in {"degraded", "error"}:
            degraded_components.append("market_context")
        if calendar_degraded:
            degraded_components.append("economic_calendar")
        if degraded_sources:
            unresolved_bls_sources = [
                name for name in degraded_sources
                if not (name == "US BLS Employment Situation" and employment_fallback_ok)
            ]
            if unresolved_bls_sources:
                degraded_components.append("bls_primary_release")
        if gdelt_state.get("enabled") and gdelt_state.get("state") not in {"ok", "fallback_active"}:
            degraded_components.append("gdelt_discovery")
        if bluesky_state.get("enabled") and bluesky_state.get("state") == "error":
            degraded_components.append("bluesky_ingestion")
        if not employment_fallback_ok and (
            bls_employment_state.get("status") == "error" or fred_state.get("status") == "error"
        ):
            degraded_components.append("employment_data_fallback")
        worker_health = getattr(hub, "worker_health", {}) or {}
        degraded_workers = [
            name for name, state in worker_health.items()
            if state.get("status") in {"degraded", "restarting", "stopped"}
        ]
        if degraded_workers:
            degraded_components.append("background_workers")
        telegram_delivery = getattr(hub, "telegram_health", {"status": "not_started"})
        if telegram_delivery.get("status") == "degraded":
            degraded_components.append("telegram_delivery")
        degraded = bool(degraded_components)
        return web.json_response({
            "status": "degraded" if degraded else "ok", "service": "market-radar",
            "process": {
                "started_at": _PROCESS_STARTED_AT.isoformat(),
                "uptime_seconds": max(0, int(time.monotonic() - _PROCESS_STARTED_MONOTONIC)),
            },
            "degraded_sources": degraded_sources, "degraded_components": degraded_components,
            "calendar": {"status": "ok" if calendar_healthy else "degraded",
                         "events": len(getattr(hub, "calendar_events", {})), "sources": calendar_sources},
            "stream": hub.status(), "active_sse_clients": len(hub.clients),
            "workers": worker_health,
            "degraded_workers": degraded_workers,
            "telegram_delivery": telegram_delivery,
            "source_freshness": {name: {key: state.get(key) for key in ("status","last_success","last_checked","last_error","consecutive_failures","lag_ms","last_ms") if key in state}
                                 for name,state in collector.source_health.items()},
            "bluesky": bluesky_state,
            "x": x_state,
            "market_context": getattr(hub, "market_context_health", {"state": "not_started", "symbols": {}}),
            "bls_employment": bls_employment_state,
            "fred_employment": fred_state,
            "x_intel": x_state,
            "gdelt": gdelt_state,
            "public_scraper": scraper.status() if scraper else {"enabled": False},
            "sources": collector.source_health, "latency": metrics.snapshot(),
        })

    news_cache = {"body": None, "updated_at": 0.0}

    def build_news_body(limit=200):
        started = time.perf_counter()
        items = [dict(item) for item in store.latest_items(2000)
                 if item.get("event_type") != "macro_release_snapshot"]
        # Publisher time is the only chronology suitable for the public feed.
        # Undated bootstrap records deliberately sort behind every dated story.
        items.sort(key=_news_publication_epoch, reverse=True)
        capped = items[:min(200, max(1, limit))]
        # Keep the rich story drawer data, but only enrich the rows returned.
        for item in capped:
            if str(item.get("summary") or "").strip().startswith(
                "Existing listing captured during initial official-source bootstrap."
            ):
                item["summary"] = ""
            if str(item.get("source") or "").casefold() == "u.s. cftc":
                item["category"] = "Business"
            item_id = str(item.get("id") or item.get("link") or item.get("title") or "unknown")
            fingerprint_payload = {
                "title": item.get("title"), "summary": item.get("summary"),
                "source": item.get("source"), "is_original_source": item.get("is_original_source"),
                "related_coverage": item.get("related_coverage") or [],
                "event_evolution": item.get("event_evolution") or [],
                "historical": bool(item.get("historical_seed") or item.get("stale_archive")),
            }
            fingerprint = hashlib.sha256(json.dumps(
                fingerprint_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
            ).encode("utf-8")).hexdigest()
            with _NEWS_ENRICHMENT_CACHE_LOCK:
                cached = _NEWS_ENRICHMENT_CACHE.get(item_id)
                if cached and cached[0] == fingerprint:
                    _NEWS_ENRICHMENT_CACHE.move_to_end(item_id)
                    item.update(cached[1])
                    continue
            current_classification = classify(str(item.get("title") or ""), str(item.get("summary") or ""))
            item["level"] = current_classification.level
            item["score"] = current_classification.score
            item["assets"] = current_classification.assets
            item["reason"] = current_classification.reason
            item["bias"] = current_classification.bias
            item["importance_breakdown"] = current_classification.importance_breakdown
            item["scoring_model"] = "weighted_v2"
            item["is_historical"] = fingerprint_payload["historical"]
            item.update(analyze_story(item))
            item.update(apply_event_evolution_score(item))
            enriched_fields = {key: value for key, value in item.items() if key not in {
                "id", "source", "title", "summary", "link", "published", "detected", "source_timestamp",
                "source_url", "author", "source_author", "category", "feed_category", "platform",
                "transport", "verification_status", "publication_status", "first_seen_at", "timestamps",
                "updated_at", "source_title", "source_summary", "editorial_rewrite_status", "editorial_rewrite_model", "source_fallback", "is_original_source", "discovery_layer", "discovery_timestamp", "publication_time_type", "related_coverage", "coverage_count", "conflicting_reports", "editorial_review_required", "editorial_review_reason",
                "historical_seed", "stale_archive", "bootstrap_snapshot", "release_metrics", "event_type",
                "event_key", "dedupe_key", "priority_source", "priority_reason", "source_type",
            }}
            with _NEWS_ENRICHMENT_CACHE_LOCK:
                _NEWS_ENRICHMENT_CACHE[item_id] = (fingerprint, enriched_fields)
                _NEWS_ENRICHMENT_CACHE.move_to_end(item_id)
                while len(_NEWS_ENRICHMENT_CACHE) > _NEWS_ENRICHMENT_CACHE_MAX:
                    _NEWS_ENRICHMENT_CACHE.popitem(last=False)
        payload = {"items": capped, "count": len(capped),
                   "available": len(items), "limit": min(200, max(1, limit))}
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        metrics.record("api_news_snapshot_build", (time.perf_counter() - started) * 1000)
        return body

    async def refresh_news_cache():
        # Enrichment/JSON serialization is CPU work; keep it off aiohttp's event
        # loop so SSE heartbeats and live event delivery are not delayed.
        body = await asyncio.to_thread(build_news_body, 200)
        news_cache["body"] = body
        news_cache["updated_at"] = time.monotonic()

    async def news_cache_worker():
        while True:
            # SSE delivers stories immediately. Keep the REST recovery snapshot
            # fresh without rebuilding it on every request.
            refresh_seconds = max(5, int(os.getenv("NEWS_CACHE_REFRESH_SECONDS", "10")))
            await asyncio.sleep(refresh_seconds)
            try:
                await refresh_news_cache()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("News snapshot refresh failed; serving the last valid snapshot")

    async def start_news_cache(app):
        try:
            await refresh_news_cache()
        except Exception:
            log.exception("Initial news snapshot build failed; endpoint will build on demand")
        app[_NEWS_CACHE_TASK] = asyncio.create_task(news_cache_worker(), name="api-news-snapshot-cache")

    async def stop_news_cache(app):
        task = app.get(_NEWS_CACHE_TASK)
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def news(request):
        try:
            limit = min(200, max(1, int(request.query.get("limit", 200))))
        except (TypeError, ValueError):
            limit = 200
        if limit == 200 and news_cache["body"] is not None:
            metrics.record("api_news_cache_hit", 0)
            return web.Response(body=news_cache["body"], content_type="application/json",
                                headers={"Cache-Control": "no-store"})
        body = await asyncio.to_thread(build_news_body, limit)
        return web.Response(body=body, content_type="application/json",
                            headers={"Cache-Control": "no-store"})

    async def stream(request):
        return await hub.sse(request)

    async def history(request):
        try:
            limit=min(500,max(1,int(request.query.get("limit",200))))
            after_id=max(0,int(request.query.get("after_id",0)))
        except (TypeError,ValueError):
            return web.json_response({"error":"limit and after_id must be integers"},status=400)
        rows=store.stream_events_after(after_id,limit) if after_id else store.latest_stream_events(limit)
        rows=[row for row in rows if (row.get("data") or {}).get("event_type") != "macro_release_snapshot"]
        return web.json_response({"events":rows,"count":len(rows),
            "cursor":rows[-1]["id"] if rows else after_id,"durable":True})

    async def sources(_):
        bluesky_state = xintel.status()
        x_state = {
            "enabled": False, "state": "disabled", "platform": "x",
            "provider": None, "authentication_required": True,
            "configuration_message": "No permitted X provider is configured. Market Radar uses Bluesky public search instead; it is not an X feed.",
        }
        return web.json_response({
            "rss": collector.source_health,
            "bluesky": bluesky_state,
            "x": x_state,
            "bls_employment": collector.source_health.get("BLS Employment Time Series", {"status": "not_started"}),
            "fred_employment": collector.source_health.get("FRED Employment CSV", {"status": "not_started"}),
            "x_intel": x_state,
            "gdelt": gdelt.status() if gdelt else {"enabled": False},
            "calendar": {"sources": getattr(hub, "calendar_sources", {}), "events": len(getattr(hub, "calendar_events", {}))},
            "public_scraper": scraper.status() if scraper else {"enabled": False},
            "market_context": getattr(hub, "market_context_health", {"state": "not_started", "symbols": {}}),
        })

    async def latency(_):
        return web.json_response(metrics.snapshot())

    async def events(_):
        # This diagnostic endpoint reads the bounded process cache only.
        packets = list(hub.recent)
        visible = [packet for packet in packets
                   if (packet.get("data") or {}).get("event_type") != "macro_release_snapshot"]
        return web.json_response({"events": visible[-200:]})

    async def calendar(_):
        events = getattr(hub, "calendar_events", {})
        sources = getattr(hub, "calendar_sources", {})
        items = sorted((item for item in events.values() if is_valid_calendar_event(item)),
                       key=lambda item: item.get("starts_at", ""))
        return web.json_response({
            "events": items,
            "sources": sources,
            "status": "ok" if items else "loading" if not sources else "degraded",
            "updated_at": max((s.get("last_success", "") for s in sources.values()), default=None),
        })

    async def market_state(_):
        # Prices, liquidation tape and summary are hot process state. Dashboard
        # refreshes and SSE reconnect recovery must not issue SQL queries.
        packets = list(hub.recent)
        liquidation_packets = [p for p in packets if p.get("event") == "liquidation"][-100:]
        summary = hub.latest_liquidation_summary
        tickers = dict(hub.latest_tickers)
        liquidations = [packet["data"] for packet in liquidation_packets]
        return web.json_response({
            "liquidations": list(reversed(liquidations)),
            "liquidation_summary": summary,
            "tickers": tickers,
            "calendar": [item for item in getattr(hub, "calendar_events", {}).values()
                         if is_valid_calendar_event(item)],
        })

    async def ingest(request):
        token = os.getenv("INGEST_BEARER_TOKEN", "").strip()
        if not token:
            return web.json_response({"error": "push ingestion is not configured"}, status=503)
        supplied = request.headers.get("Authorization", "")
        if not secrets.compare_digest(supplied, "Bearer " + token):
            return web.json_response({"error": "unauthorized"}, status=401)
        try:
            payload = await request.json()
        except Exception:
            return web.json_response({"error": "expected JSON"}, status=400)
        if not isinstance(payload, dict):
            return web.json_response({"error": "JSON body must be an object"}, status=400)
        title = clean_ingest_text(payload.get("title") or payload.get("text"), 500)
        source = clean_ingest_text(payload.get("source"), 160)
        link = str(payload.get("link") or payload.get("url") or "").strip()[:2048]
        if not title or not source or not link or not valid_public_http_url(link):
            return web.json_response({"error": "title, source and a valid public http(s) link are required"}, status=422)
        raw_published = payload.get("published")
        published = normalize_ingest_timestamp(raw_published)
        if raw_published not in (None, "") and published is None:
            return web.json_response(
                {"error": "published must be a timezone-aware ISO timestamp within the last 365 days and no more than 10 minutes ahead"},
                status=422,
            )
        platform = clean_ingest_text(payload.get("platform"), 32).lower() or None
        category = clean_ingest_text(payload.get("category"), 48) or (
            "Social" if platform in {"x", "bluesky"} else "Finance"
        )
        author = clean_ingest_text(payload.get("author"), 160) or None
        source_type = clean_ingest_text(payload.get("source_type"), 48) or "push_webhook"
        priority_source = payload.get("priority_source", False)
        if not isinstance(priority_source, bool):
            return web.json_response({"error": "priority_source must be a boolean"}, status=400)
        summary = clean_ingest_text(payload.get("summary"), 2000, multiline=True)
        detected_at = datetime.now(timezone.utc)
        dedupe_key = build_dedupe_key(title, link, detected_at)
        item_id = dedupe_key
        if store.has_seen(item_id):
            return web.json_response({"status": "duplicate", "id": item_id}, status=200)
        classification = classify(title, summary)
        item = {
            "id": item_id, "dedupe_key": dedupe_key, "transport": "webhook",
            "source": source, "title": title, "summary": summary,
            "link": link, "published": published,
            "timestamp_type": "source_published_at" if published else "server_detection_time",
            "detected": detected_at.isoformat(),
            "level": classification.level, "score": classification.score,
            "assets": classification.assets, "reason": classification.reason,
            "bias": classification.bias, "importance_breakdown": classification.importance_breakdown,
            "scoring_model": "weighted_v2",
            "category": category,
            "platform": platform, "author": author,
        }
        event = source_event(item, source_type)
        event["priority_source"] = priority_source
        if event["priority_source"]:
            event["priority_reason"] = "Upstream marked this account as a primary source"
        await publish_source_event(event, store, hub)
        if gdelt and event.get("platform") in {"x", "bluesky"}:
            gdelt.enqueue(event)
        return web.json_response({"status": "accepted", "id": item_id}, status=202)

    app.on_startup.append(start_news_cache)
    app.on_cleanup.append(stop_news_cache)

    app.router.add_get("/", root)
    app.router.add_get("/health", health)
    app.router.add_get("/api/news", news)
    app.router.add_get("/api/stream", stream)
    app.router.add_get("/api/history", history)
    app.router.add_get("/api/sources", sources)
    app.router.add_get("/api/latency", latency)
    app.router.add_get("/api/events", events)
    app.router.add_get("/api/calendar", calendar)
    app.router.add_get("/api/market-state", market_state)
    app.router.add_post("/api/ingest", ingest)
    return app
