import asyncio
import logging
from aiohttp import web, ClientSession, TCPConnector
from . import config
from .collector import Collector
from .sources import FEEDS
from .storage import Store
from .telegram import Telegram
from .stream import EventHub
from .x_intel import XIntel
from .calendar import economic_calendar
from .liquidations import LiquidationTracker, liquidation_stream, bybit_liquidation_stream
from .market_data import market_ticker_stream
from .gdelt import GDELTDiscovery
from .api import build_app
from .websocket import load_websocket_feeds, run_ws_adapter, websocket_event_worker
from .public_scraper import PublicAnnouncementScraper

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("market_radar")

async def run():
    store = Store(config.DATABASE_PATH)
    await store.start_writer()
    hub = EventHub()
    # Restore the durable calendar independently from the high-churn SSE replay buffer.
    hub.calendar_events = {
        event["id"]: event for event in store.latest_calendar_events(20000)
    }
    connector = TCPConnector(limit=60, ttl_dns_cache=300, keepalive_timeout=30)
    async with ClientSession(connector=connector) as session:
        telegram = Telegram(session, config.TELEGRAM_BOT_TOKEN, config.TELEGRAM_CHAT_ID)
        if config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID and config.SEND_STARTUP_MESSAGE:
            try:
                await telegram.startup()
            except Exception:
                log.exception("Telegram startup notification failed")

        collector = Collector(session, store, telegram, FEEDS, config.POLL_INTERVAL_SECONDS,
                              config.REQUEST_TIMEOUT_SECONDS, config.MIN_ALERT_LEVEL,
                              config.BOOTSTRAP_SILENT, hub)
        gdelt = GDELTDiscovery(session, store, hub)
        xintel = XIntel(session, store, hub, gdelt)
        scraper = PublicAnnouncementScraper(session, store, hub)
        liquidation_tracker = LiquidationTracker()
        app = build_app(hub, store, collector, xintel, gdelt, scraper)
        web_runner = web.AppRunner(app)
        await web_runner.setup()
        site = web.TCPSite(web_runner, config.HOST, config.PORT)
        await site.start()
        log.info("Market Radar API/SSE listening on %s:%s", config.HOST, config.PORT)

        tasks = [
            asyncio.create_task(collector.run_forever(), name="rss-collector"),
            asyncio.create_task(xintel.run(), name="x-watchlist"),
            asyncio.create_task(gdelt.run(), name="gdelt-discovery"),
            asyncio.create_task(scraper.run(), name="official-public-scraper"),
            asyncio.create_task(economic_calendar(session, hub, store), name="economic-calendar"),
            asyncio.create_task(liquidation_stream(session, hub, liquidation_tracker), name="binance-liquidations"),
            asyncio.create_task(bybit_liquidation_stream(session, hub, liquidation_tracker), name="bybit-liquidations"),
            asyncio.create_task(market_ticker_stream(session, hub), name="binance-market-tickers"),
        ]
        websocket_feeds = load_websocket_feeds()
        if websocket_feeds:
            websocket_queue = asyncio.Queue(maxsize=config.WEBSOCKET_QUEUE_SIZE)
            tasks.append(asyncio.create_task(
                websocket_event_worker(websocket_queue, store, hub), name="websocket-event-writer"
            ))
            for feed in websocket_feeds:
                tasks.append(asyncio.create_task(
                    run_ws_adapter(feed, websocket_queue), name=f"websocket-{feed['name']}"
                ))
            log.info("Started %d configurable WebSocket news adapters", len(websocket_feeds))
        else:
            log.info("No WebSocket news feeds configured; RSS remains active")
        try:
            await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await web_runner.cleanup()
            await store.stop_writer()
            store.close()

if __name__ == "__main__":
    asyncio.run(run())
