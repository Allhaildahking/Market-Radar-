import os
from aiohttp import web
from .latency import metrics

_ALLOWED = [value.strip() for value in os.getenv("MARKET_RADAR_CORS_ORIGINS", "*").split(",") if value.strip()]

@web.middleware
async def cors_middleware(request, handler):
    if request.method == "OPTIONS":
        response = web.Response(status=204)
    else:
        response = await handler(request)
    origin = request.headers.get("Origin", "")
    allowed = "*" if "*" in _ALLOWED else (origin if origin in _ALLOWED else None)
    if allowed:
        response.headers["Access-Control-Allow-Origin"] = allowed
        response.headers["Vary"] = "Origin"
        response.headers["Access-Control-Allow-Methods"] = "GET, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, Last-Event-ID, Cache-Control"
        response.headers["Access-Control-Max-Age"] = "600"
    return response

def build_app(hub, store, collector, xintel, gdelt=None):
    app = web.Application(middlewares=[cors_middleware])

    async def health(_):
        return web.json_response({
            "status": "ok", "service": "market-radar",
            "stream": hub.status(),
            "x_intel": xintel.status(),
            "gdelt": gdelt.status() if gdelt else {"enabled": False},
            "sources": collector.source_health,
            "latency": metrics.snapshot(),
        })

    async def news(request):
        try:
            limit = int(request.query.get("limit", 50))
        except (TypeError, ValueError):
            limit = 50
        limit = min(200, max(1, limit))
        return web.json_response({"items": store.latest_items(limit)})

    async def stream(request):
        return await hub.sse(request)

    async def sources(_):
        return web.json_response({
            "rss": collector.source_health,
            "x": xintel.status(),
            "gdelt": gdelt.status() if gdelt else {"enabled": False},
        })

    async def latency(_):
        return web.json_response(metrics.snapshot())

    async def events(_):
        return web.json_response({"events": list(hub.recent)[-200:]})

    app.router.add_get("/health", health)
    app.router.add_get("/api/news", news)
    app.router.add_get("/api/stream", stream)
    app.router.add_get("/api/sources", sources)
    app.router.add_get("/api/latency", latency)
    app.router.add_get("/api/events", events)
    return app
