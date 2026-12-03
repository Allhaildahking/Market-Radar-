from aiohttp import web
def build_app(hub,store,collector,xintel):
 app=web.Application()
 async def health(_):return web.json_response({"status":"ok","service":"market-radar","stream_clients":len(hub.clients),"x_intel_enabled":xintel.enabled,"sources":collector.source_health})
 async def news(request):return web.json_response({"items":store.latest_items(min(200,max(1,int(request.query.get("limit",50)))))})
 async def stream(request):return await hub.sse(request)
 async def sources(_):return web.json_response({"rss":collector.source_health,"x":{"enabled":xintel.enabled,"handles":xintel.handles if xintel.enabled else []}})
 app.router.add_get("/health",health);app.router.add_get("/api/news",news);app.router.add_get("/api/stream",stream);app.router.add_get("/api/sources",sources)
 return app
