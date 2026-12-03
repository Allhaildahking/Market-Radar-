"""Free GDELT news discovery adapter; enrichment never gates original alerts."""
import asyncio, logging, time
from datetime import datetime, timezone
from urllib.parse import urlencode
import feedparser
from .collector import normalize
from .intelligence import source_event
from .cross_source import publish_source_event

log = logging.getLogger("market_radar.gdelt")
BASE = "https://api.gdeltproject.org/api/v2/doc/doc"

class GDELTDiscovery:
    def __init__(self, session, store, hub, interval=60, queries=None):
        self.session, self.store, self.hub = session, store, hub
        self.interval = max(60, int(interval))
        self.queries = queries or ["cryptocurrency OR bitcoin OR ethereum", "Federal Reserve OR inflation OR interest rates", "oil OR gold OR foreign exchange"]
        self.enabled = True
        self.last_success = None
        self.last_error = None
        self.discovered = 0

    async def run(self):
        while True:
            started = time.perf_counter()
            try:
                for query in self.queries:
                    params = urlencode({"query": query, "mode": "ArtList", "format": "rss", "sort": "DateDesc", "maxrecords": 50})
                    async with self.session.get(BASE + "?" + params, headers={"User-Agent": "MarketRadar/1.0"}) as response:
                        response.raise_for_status()
                        parsed = feedparser.parse(await response.read())
                    for entry in reversed(parsed.entries):
                        item = normalize("GDELT", entry)
                        if not item or self.store.has_seen(item["id"]):
                            continue
                        item.update({"category": "News", "discovery_source": "GDELT"})
                        enriched = source_event(item, "news_publisher")
                        await publish_source_event(enriched, self.store, self.hub)
                        self.discovered += 1
                self.last_success = datetime.now(timezone.utc).isoformat()
                self.last_error = None
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.last_error = str(exc)[:300]
                log.warning("GDELT discovery cycle failed: %s", exc)
            elapsed = time.perf_counter() - started
            await asyncio.sleep(max(1, self.interval - elapsed))

    def status(self):
        return {"enabled": self.enabled, "last_success": self.last_success, "last_error": self.last_error, "discovered": self.discovered, "interval_seconds": self.interval}
