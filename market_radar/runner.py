import asyncio
import logging
import os
from aiohttp import web, ClientSession, TCPConnector
from . import config
from .collector import Collector
from .sources import FEEDS
from .storage import Store
from .postgres_storage import PostgresStore
from .telegram import Telegram, telegram_outbox_worker
from .stream import EventHub
from .bluesky_intel import BlueskyIntel
from .calendar import economic_calendar, is_valid_calendar_event
from .bls_release import bls_employment_release_worker
from .bls_indicators import run_bls_principal_indicators
from .fred_csv_fallback import run_fred_csv_fallback
from .liquidations import LiquidationTracker, liquidation_stream, bybit_liquidation_stream
from .market_data import market_ticker_stream
from .market_context import market_context_stream
from .market_reactions import market_reaction_worker
from .gdelt import GDELTDiscovery
from .api import build_app
from .websocket import load_websocket_feeds, run_ws_adapter, market_event_worker
from .public_scraper import PublicAnnouncementScraper
from .intelligence_migrations import apply_postgres_intelligence_migration

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("market_radar")


async def storage_maintenance_cycle(store):
    """Flush queued writes and enforce rolling SSE retention once."""
    flush = getattr(store, "flush_pending_writes", None)
    written = await flush() if callable(flush) else 0
    retention_days = max(1, int(os.getenv("STREAM_EVENT_RETENTION_DAYS", "7")))
    cleanup = getattr(store, "cleanup_stream_events", None)
    if callable(cleanup):
        deleted = await asyncio.to_thread(cleanup, retention_days)
    else:
        deleted = await store.write("cleanup_stream_events", retention_days)
    return written or 0, deleted or 0


async def storage_maintenance_worker(store):
    """Flush queued writes and enforce rolling SSE retention without relying on new writes."""
    flush = getattr(store, "flush_pending_writes", None)
    while True:
        await asyncio.sleep(1800 if callable(flush) else 3600)
        try:
            written, deleted = await storage_maintenance_cycle(store)
            if written:
                log.info("Flushed %d queued PostgreSQL writes (30-minute batch)", written)
            if deleted:
                retention_days = max(1, int(os.getenv("STREAM_EVENT_RETENTION_DAYS", "7")))
                log.info("Stream retention removed %d expired events (retention=%d days)", deleted, retention_days)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Storage maintenance failed; queued writes remain pending")


async def run():
    store = PostgresStore(config.DATABASE_URL) if config.DATABASE_URL else Store(config.DATABASE_PATH)
    log.info("Using %s storage backend", "PostgreSQL" if config.DATABASE_URL else "SQLite (local fallback)")
    if isinstance(store, PostgresStore):
        with store.pool.connection() as connection:
            apply_postgres_intelligence_migration(connection)
        log.info("Applied PostgreSQL intelligence migrations")
    await store.start_writer()
    expired = await store.write("cleanup_stream_events", max(1, int(os.getenv("STREAM_EVENT_RETENTION_DAYS", "7"))))
    log.info("Startup stream retention cleanup removed %d expired events", expired)
    hub = EventHub(store=store)
    hub.calendar_events = {
        event["id"]: event for event in store.latest_calendar_events(20000)
        if is_valid_calendar_event(event)
    }
    connector = TCPConnector(limit=60, ttl_dns_cache=300, keepalive_timeout=30)
    async with ClientSession(connector=connector) as session:
        telegram = Telegram(session, config.TELEGRAM_BOT_TOKEN, config.TELEGRAM_CHAT_ID)
        if config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID and config.SEND_STARTUP_MESSAGE:
            try:
                await telegram.startup()
            except Exception:
                log.exception("Telegram startup notification failed")

        market_event_queue = asyncio.Queue(maxsize=config.WEBSOCKET_QUEUE_SIZE)
        collector = Collector(session, store, telegram, FEEDS, config.POLL_INTERVAL_SECONDS,
                              config.REQUEST_TIMEOUT_SECONDS, config.MIN_ALERT_LEVEL,
                              config.BOOTSTRAP_SILENT, hub, market_event_queue,
                              user_agent=config.USER_AGENT)
        gdelt = GDELTDiscovery(session, store, hub)
        social_intel = BlueskyIntel(session, store, hub, gdelt)
        scraper = PublicAnnouncementScraper(session, store, hub)
        liquidation_tracker = LiquidationTracker()
        restored_liquidations = liquidation_tracker.restore(
            store.latest_stream_events_by_type(["liquidation"], 5000)
        )
        log.info("Restored %d liquidation events from the current rolling window", restored_liquidations)
        idle_mode = getattr(store, "enable_idle_mode", None)
        if callable(idle_mode):
            await idle_mode()
            log.info("Enabled in-memory read caches and 30-minute PostgreSQL write-behind batching")
        app = build_app(hub, store, collector, social_intel, gdelt, scraper)
        web_runner = web.AppRunner(app)
        await web_runner.setup()
        site = web.TCPSite(web_runner, config.HOST, config.PORT)
        await site.start()
        log.info("Market Radar API/SSE listening on %s:%s", config.HOST, config.PORT)

        tasks = [
            asyncio.create_task(storage_maintenance_worker(store), name="storage-maintenance"),
            asyncio.create_task(collector.run_forever(), name="rss-collector"),
            asyncio.create_task(telegram_outbox_worker(store, telegram), name="telegram-outbox"),
            asyncio.create_task(social_intel.run(), name="bluesky-market-intelligence"),
            asyncio.create_task(gdelt.run(), name="gdelt-discovery"),
            asyncio.create_task(scraper.run(), name="official-public-scraper"),
            asyncio.create_task(economic_calendar(session, hub, store), name="economic-calendar"),
            asyncio.create_task(bls_employment_release_worker(session, hub, store), name="bls-employment-release"),
            asyncio.create_task(run_bls_principal_indicators(session, store, hub, collector), name="bls-principal-indicators"),
            asyncio.create_task(run_fred_csv_fallback(session, store, hub, collector), name="fred-employment-csv-fallback"),
            asyncio.create_task(liquidation_stream(session, hub, liquidation_tracker), name="binance-liquidations"),
            asyncio.create_task(bybit_liquidation_stream(session, hub, liquidation_tracker), name="bybit-liquidations"),
            asyncio.create_task(liquidation_tracker.run(hub), name="liquidation-health-snapshot"),
            asyncio.create_task(market_ticker_stream(session, hub), name="binance-market-tickers"),
            asyncio.create_task(market_context_stream(session, hub), name="cross-asset-market-context"),
            asyncio.create_task(market_reaction_worker(hub, store), name="market-reaction-tracker"),
        ]
        tasks.append(asyncio.create_task(
            market_event_worker(market_event_queue, store, hub, telegram, config.MIN_ALERT_LEVEL),
            name="market-event-writer",
        ))
        websocket_feeds = load_websocket_feeds()
        if websocket_feeds:
            for feed in websocket_feeds:
                tasks.append(asyncio.create_task(
                    run_ws_adapter(feed, market_event_queue), name=f"websocket-{feed['name']}"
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
