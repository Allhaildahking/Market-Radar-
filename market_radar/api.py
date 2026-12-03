from aiohttp import web
from .latency import metrics

def build_app(hub, store, collector, xintel, gdelt=None):
    app = web.Application()

    async def health(_):
        return web.json_response({
            "status": "ok", "service": "market-radar",
            "stream_clients": len(hub.clients),
            "x_intel": xintel.status(),
            "gdelt": gdelt.status() if gdelt else {"enabled": False},
            "sources": collector.source_health,
        })

    async def news(request):
        limit = min(200, max(1, int(request.query.get("limit", 50))))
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

    app.router.add_get("/health", health)
    app.router.add_get("/api/news", news)
    app.router.add_get("/api/stream", stream)
    app.router.add_get("/api/sources", sources)
    app.router.add_get("/api/latency", latency)
    return app
