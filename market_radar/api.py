import os
import secrets
import time
from datetime import datetime, timezone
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

def _origin_allowed(origin):
    return not origin or origin.rstrip("/") in _ALLOWED

@web.middleware
async def cors_middleware(request, handler):
    origin=request.headers.get("Origin","")
    if not _origin_allowed(origin):
        return web.json_response({"error":"origin not allowed"},status=403)
    if request.method=="OPTIONS":
        response=web.Response(status=204)
    else:
        token=os.getenv("MARKET_RADAR_READ_TOKEN","").strip()
        if token and request.method=="GET" and request.path.startswith("/api/"):
            auth=request.headers.get("Authorization","")
            query=request.query.get("token","")
            if not (secrets.compare_digest(auth,"Bearer "+token) or
                    (query and secrets.compare_digest(query,token))):
                return web.json_response({"error":"unauthorized"},status=401)
        response=await handler(request)
    if origin:
        response.headers["Access-Control-Allow-Origin"]=origin.rstrip("/")
        response.headers["Vary"]="Origin"
        response.headers["Access-Control-Allow-Methods"]="GET, POST, OPTIONS"
        response.headers["Access-Control-Allow-Headers"]="Content-Type, Last-Event-ID, Cache-Control, Authorization"
        response.headers["Access-Control-Max-Age"]="600"
    return response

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
        bls_employment_state = collector.source_health.get("BLS Employment Time Series", {"status": "not_started"})
        fred_state = collector.source_health.get("FRED Employment CSV", {"status": "not_started"})
        employment_fallback_ok = bls_employment_state.get("status") == "ok" or fred_state.get("status") in {"ok", "standby"}
        degraded_components = []
        if calendar_degraded:
            degraded_components.append("economic_calendar")
        if degraded_sources:
            unresolved_bls_sources = [
                name for name in degraded_sources
                if not (name == "US BLS Employment Situation" and employment_fallback_ok)
            ]
            if unresolved_bls_sources:
                degraded_components.append("bls_primary_release")
        if gdelt_state.get("enabled") and (
            gdelt_state.get("rate_limited")
            or gdelt_state.get("last_error")
            or int(gdelt_state.get("consecutive_failures") or 0) > 0
        ):
            degraded_components.append("gdelt_discovery")
        if bluesky_state.get("enabled") and bluesky_state.get("state") == "error":
            degraded_components.append("bluesky_ingestion")
        if not employment_fallback_ok and (
            bls_employment_state.get("status") == "error" or fred_state.get("status") == "error"
        ):
            degraded_components.append("employment_data_fallback")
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
            "source_freshness": {name: {key: state.get(key) for key in ("status","last_success","last_checked","last_error","consecutive_failures","lag_ms","last_ms") if key in state}
                                 for name,state in collector.source_health.items()},
            "bluesky": bluesky_state,
            "bls_employment": bls_employment_state,
            "fred_employment": fred_state,
            # Compatibility alias for older clients; provider metadata identifies Bluesky.
            "x_intel": bluesky_state,
            "gdelt": gdelt_state,
            "public_scraper": scraper.status() if scraper else {"enabled": False},
            "sources": collector.source_health, "latency": metrics.snapshot(),
        })

    async def news(request):
        try:
            limit = int(request.query.get("limit", 200))
        except (TypeError, ValueError):
            limit = 200
        items = [dict(item) for item in store.latest_items(2000)
                 if item.get("event_type") != "macro_release_snapshot"]
        # Publisher time is the only chronology suitable for the public feed.
        # Undated bootstrap records deliberately sort behind every dated story.
        items.sort(key=lambda item: item.get("source_timestamp") or item.get("published") or "", reverse=True)
        capped = items[:min(200, max(1, limit))]
        # Run enrichment only for records that can actually be returned. Doing
        # this for the full 2,000-row working set on every request wasted CPU
        # and increased tail latency without changing the response.
        for item in capped:
            if str(item.get("summary") or "").strip().startswith(
                "Existing listing captured during initial official-source bootstrap."
            ):
                item["summary"] = ""
            if str(item.get("source") or "").casefold() == "u.s. cftc":
                item["category"] = "Business"
            current_classification = classify(str(item.get("title") or ""), str(item.get("summary") or ""))
            item["level"] = current_classification.level
            item["score"] = current_classification.score
            item["assets"] = current_classification.assets
            item["reason"] = current_classification.reason
            item["bias"] = current_classification.bias
            item["importance_breakdown"] = current_classification.importance_breakdown
            item["scoring_model"] = "weighted_v2"
            item["is_historical"] = bool(item.get("historical_seed") or item.get("stale_archive"))
            item.update(analyze_story(item))
            item.update(apply_event_evolution_score(item))
        return web.json_response({"items": capped, "count": len(capped),
                                  "available": len(items), "limit": min(200, max(1, limit))})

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
        return web.json_response({
            "rss": collector.source_health,
            "bluesky": bluesky_state,
            "bls_employment": collector.source_health.get("BLS Employment Time Series", {"status": "not_started"}),
            "fred_employment": collector.source_health.get("FRED Employment CSV", {"status": "not_started"}),
            # Keep the old key during the frontend transition; it is not an X feed.
            "x": bluesky_state,
            "gdelt": gdelt.status() if gdelt else {"enabled": False},
            "calendar": {"sources": getattr(hub, "calendar_sources", {}), "events": len(getattr(hub, "calendar_events", {}))},
            "public_scraper": scraper.status() if scraper else {"enabled": False},
        })

    async def latency(_):
        return web.json_response(metrics.snapshot())

    async def events(_):
        # The replay table is the durable source of truth. The in-memory deque
        # is only a hot cache and is empty after a process restart.
        packets = store.latest_stream_events(500) if hasattr(store, "latest_stream_events") else list(hub.recent)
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
        # Query event classes separately: high-frequency ticker updates must not
        # evict the most recent liquidation summary from the first-page snapshot.
        typed_reader = getattr(store, "latest_stream_events_by_type", None)
        if callable(typed_reader):
            liquidation_packets = typed_reader(["liquidation"], 100)
            summary_packets = typed_reader(["liquidation_summary"], 1)
            ticker_packets = typed_reader(["ticker"], 100)
        else:
            packets = store.latest_stream_events(500) if hasattr(store, "latest_stream_events") else list(hub.recent)
            if not packets:
                packets = list(hub.recent)
            liquidation_packets = [p for p in packets if p.get("event") == "liquidation"][-100:]
            summary_packets = [p for p in packets if p.get("event") == "liquidation_summary"][-1:]
            ticker_packets = [p for p in packets if p.get("event") == "ticker"][-100:]
        liquidations = [packet["data"] for packet in liquidation_packets]
        summary = summary_packets[-1]["data"] if summary_packets else None
        tickers = {}
        for packet in ticker_packets:
            item = packet["data"]
            if item.get("symbol"):
                tickers[item["symbol"]] = item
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
        title = str(payload.get("title") or payload.get("text") or "").strip()[:500]
        source = str(payload.get("source") or "").strip()[:160]
        link = str(payload.get("link") or payload.get("url") or "").strip()[:2048]
        try:
            parsed_link = urlparse(link)
            valid_public_link = (
                parsed_link.scheme.lower() in {"http", "https"}
                and bool(parsed_link.hostname)
                and not parsed_link.username
                and not parsed_link.password
            )
        except ValueError:
            valid_public_link = False
        if not title or not source or not link or not valid_public_link:
            return web.json_response({"error": "title, source and a valid public http(s) link are required"}, status=422)
        summary = str(payload.get("summary") or "")[:2000]
        detected_at = datetime.now(timezone.utc)
        dedupe_key = build_dedupe_key(title, link, detected_at)
        item_id = dedupe_key
        if store.has_seen(item_id):
            return web.json_response({"status": "duplicate", "id": item_id}, status=200)
        classification = classify(title, summary)
        item = {
            "id": item_id, "dedupe_key": dedupe_key, "transport": "webhook",
            "source": source, "title": title, "summary": summary,
            "link": link, "published": payload.get("published"),
            "detected": detected_at.isoformat(),
            "level": classification.level, "score": classification.score,
            "assets": classification.assets, "reason": classification.reason,
            "bias": classification.bias, "importance_breakdown": classification.importance_breakdown,
            "scoring_model": "weighted_v2",
            "category": payload.get("category") or ("Social" if payload.get("platform") == "x" else "Finance"),
            "platform": payload.get("platform"), "author": payload.get("author"),
        }
        event = source_event(item, str(payload.get("source_type") or "push_webhook"))
        event["priority_source"] = bool(payload.get("priority_source"))
        if event["priority_source"]:
            event["priority_reason"] = "Upstream marked this account as a primary source"
        await publish_source_event(event, store, hub)
        if gdelt and event.get("platform") == "x":
            gdelt.enqueue(event)
        return web.json_response({"status": "accepted", "id": item_id}, status=202)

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
