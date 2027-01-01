import asyncio
import logging
import os
from datetime import datetime, timezone
from aiohttp import web, ClientSession, TCPConnector
from . import config
from .collector import Collector
from .sources import FEEDS
from .storage import Store
from .postgres_storage import PostgresStore
from .telegram import Telegram, telegram_outbox_worker
from .stream import EventHub
from .bluesky_intel import BlueskyIntel
from .x_intel import XIntel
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
from .editorial_rewriter import editorial_rewrite_worker, enabled as editorial_rewrite_enabled
from .news_providers import gnews_worker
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
    tick_cleanup = getattr(store, "cleanup_market_ticks", None)
    tick_retention_days = max(1, int(os.getenv("MARKET_TICK_RETENTION_DAYS", "30")))
    tick_deleted = (
        await asyncio.to_thread(tick_cleanup, tick_retention_days)
        if callable(tick_cleanup) else 0
    )
    return written or 0, deleted or 0, tick_deleted or 0


async def storage_maintenance_worker(store):
    """Flush queued writes and enforce rolling SSE retention without relying on new writes."""
    flush = getattr(store, "flush_pending_writes", None)
    while True:
        await asyncio.sleep(1800 if callable(flush) else 3600)
        try:
            written, deleted, tick_deleted = await storage_maintenance_cycle(store)
            if written:
                log.info("Flushed %d queued PostgreSQL writes (30-minute batch)", written)
            if deleted:
                retention_days = max(1, int(os.getenv("STREAM_EVENT_RETENTION_DAYS", "7")))
                log.info("Stream retention removed %d expired events (retention=%d days)", deleted, retention_days)
            if tick_deleted:
                tick_retention_days = max(1, int(os.getenv("MARKET_TICK_RETENTION_DAYS", "30")))
                log.info("Market tick retention removed %d snapshots (retention=%d days)", tick_deleted, tick_retention_days)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Storage maintenance failed; queued writes remain pending")


async def market_tick_snapshot_worker(hub, store, interval_seconds=60):
    """Persist a bounded one-minute market quote sample for audit and reaction analysis."""
    interval = max(30, int(interval_seconds))
    while True:
        await asyncio.sleep(interval)
        quotes = list(getattr(hub, "latest_tickers", {}).values())
        if not quotes:
            continue
        try:
            saved = await store.write("save_market_tick_batch", quotes)
            if saved:
                log.info("Persisted %d minute-bucketed market quote snapshots", saved)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Market quote snapshot persistence failed")


async def supervise_worker(name, factory, hub):
    """Keep long-running workers alive and expose restart/failure state to /health."""
    state = hub.worker_health.setdefault(name, {
        "status": "starting", "restart_count": 0, "consecutive_failures": 0,
    })
    while True:
        state["status"] = "running"
        state["last_started_at"] = datetime.now(timezone.utc).isoformat()
        try:
            await factory()
        except asyncio.CancelledError:
            state["status"] = "stopped"
            state["stopped_at"] = datetime.now(timezone.utc).isoformat()
            raise
        except Exception as exc:
            state["status"] = "degraded"
            state["restart_count"] = int(state.get("restart_count", 0)) + 1
            state["consecutive_failures"] = int(state.get("consecutive_failures", 0)) + 1
            state["last_failure_at"] = datetime.now(timezone.utc).isoformat()
            state["last_error_type"] = type(exc).__name__
            log.exception("Worker %s failed; restarting with bounded backoff", name)
            delay = min(300, 2 ** min(state["consecutive_failures"], 8))
            state["retry_in_seconds"] = delay
            await asyncio.sleep(delay)
        else:
            # These workers are designed to run forever. A clean return is still
            # unexpected, so restart it rather than silently losing coverage.
            state["status"] = "restarting"
            state["restart_count"] = int(state.get("restart_count", 0)) + 1
            state["consecutive_failures"] = int(state.get("consecutive_failures", 0)) + 1
            state["last_failure_at"] = datetime.now(timezone.utc).isoformat()
            state["last_error_type"] = "UnexpectedWorkerExit"
            await asyncio.sleep(min(60, 2 ** min(state["consecutive_failures"], 6)))


def _supervised_task(name, factory, hub):
    return asyncio.create_task(supervise_worker(name, factory, hub), name=name)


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
    hub.worker_health = {}
    hub.telegram_health = {
        "status": "starting", "sent_total": 0, "rejected_total": 0,
        "unknown_total": 0, "filtered_total": 0, "outbox_read_failures": 0,
        "consecutive_failures": 0,
    }
    hub.calendar_events = {
        event["id"]: event for event in store.latest_calendar_events(20000)
        if is_valid_calendar_event(event)
    }
    connector = TCPConnector(limit=60, ttl_dns_cache=300, keepalive_timeout=30)
    async with ClientSession(connector=connector) as session:
        telegram = Telegram(session, config.TELEGRAM_BOT_TOKEN, config.TELEGRAM_CHAT_ID, enabled=config.TELEGRAM_ENABLED)
        if config.TELEGRAM_ENABLED and config.SEND_STARTUP_MESSAGE:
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
        x_intel = XIntel(session, store, hub, gdelt)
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

        task_specs = [
            ("storage-maintenance", lambda: storage_maintenance_worker(store)),
            ("rss-collector", lambda: collector.run_forever()),
            ("telegram-outbox", lambda: telegram_outbox_worker(store, telegram, hub=hub)),
            ("bluesky-market-intelligence", lambda: social_intel.run()),
            ("gdelt-discovery", lambda: gdelt.run()),
            ("official-public-scraper", lambda: scraper.run()),
            ("economic-calendar", lambda: economic_calendar(session, hub, store)),
            ("bls-employment-release", lambda: bls_employment_release_worker(session, hub, store)),
            ("bls-principal-indicators", lambda: run_bls_principal_indicators(session, store, hub, collector)),
            ("fred-employment-csv-fallback", lambda: run_fred_csv_fallback(session, store, hub, collector)),
            ("binance-liquidations", lambda: liquidation_stream(session, hub, liquidation_tracker)),
            ("bybit-liquidations", lambda: bybit_liquidation_stream(session, hub, liquidation_tracker)),
            ("liquidation-health-snapshot", lambda: liquidation_tracker.run(hub)),
            ("binance-market-tickers", lambda: market_ticker_stream(session, hub)),
            ("cross-asset-market-context", lambda: market_context_stream(session, hub)),
            ("market-reaction-tracker", lambda: market_reaction_worker(hub, store)),
            ("market-tick-audit", lambda: market_tick_snapshot_worker(hub, store)),
            ("market-event-writer", lambda: market_event_worker(market_event_queue, store, hub, telegram, config.MIN_ALERT_LEVEL)),
        ]
        if os.getenv("GNEWS_API_KEY", "").strip():
            task_specs.append(("gnews-news-provider", lambda: gnews_worker(session, store, hub)))
        if editorial_rewrite_enabled():
            task_specs.append(("editorial-copy-desk", lambda: editorial_rewrite_worker(session, store, hub)))
        if x_intel.enabled:
            task_specs.append(("x-watchlist-intelligence", lambda: x_intel.run()))
            log.info("X watchlist ingestion enabled for %d configured handles", len(x_intel.handles))
        tasks = [_supervised_task(name, factory, hub) for name, factory in task_specs]
        websocket_feeds = load_websocket_feeds()
        if websocket_feeds:
            for feed in websocket_feeds:
                name = f"websocket-{feed['name']}"
                tasks.append(_supervised_task(name, lambda feed=feed: run_ws_adapter(feed, market_event_queue), hub))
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
