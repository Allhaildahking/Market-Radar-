"""Free GDELT discovery, with event-triggered searches for newly published source posts."""
import asyncio
import logging
import re
import time
from datetime import datetime, timezone
from urllib.parse import urlencode
import feedparser
from .collector import normalize
from .intelligence import source_event
from .cross_source import publish_source_event

log = logging.getLogger("market_radar.gdelt")
BASE = "https://api.gdeltproject.org/api/v2/doc/doc"
STOP = {"the","and","for","with","from","that","this","after","before","says","said","into","over","will","has","have","are","was","were","its","new","today","about"}

class GDELTDiscovery:
    def __init__(self, session, store, hub, interval=60, queries=None):
        self.session, self.store, self.hub = session, store, hub
        self.interval = max(15, int(interval))
        self.queries = queries or [
            "cryptocurrency OR bitcoin OR ethereum",
            "Federal Reserve OR inflation OR interest rates",
            "oil OR gold OR foreign exchange",
        ]
        self.pending = asyncio.Queue(maxsize=250)
        self.wakeup = asyncio.Event()
        self.enabled = True
        self.last_success = None
        self.last_error = None
        self.discovered = 0
        self.targeted_searches = 0

    def enqueue(self, item):
        title = (item.get("title") or "").strip()
        terms = [word for word in re.findall(r"[A-Za-z0-9]{3,}", title) if word.lower() not in STOP]
        unique = list(dict.fromkeys(terms))[:7]
        if len(unique) < 2:
            return False
        query = " OR ".join('"' + word.replace('"', "") + '"' for word in unique)
        try:
            self.pending.put_nowait({"query": query, "origin_id": item.get("id"), "title": title})
            self.wakeup.set()
            return True
        except asyncio.QueueFull:
            log.warning("GDELT targeted search queue full; skipping %s", item.get("id"))
            return False

    async def _search(self, query, targeted=False):
        params = urlencode({"query": query, "mode": "ArtList", "format": "rss", "sort": "DateDesc", "maxrecords": 50})
        async with self.session.get(BASE + "?" + params, headers={"User-Agent": "MarketRadar/1.0"}) as response:
            response.raise_for_status()
            parsed = feedparser.parse(await response.read())
        for entry in reversed(parsed.entries):
            item = normalize("GDELT", entry)
            if not item or self.store.has_seen(item["id"]):
                continue
            item.update({"category": "News", "discovery_source": "GDELT", "discovery_query": query})
            enriched = source_event(item, "news_publisher")
            await publish_source_event(enriched, self.store, self.hub)
            self.discovered += 1
        self.last_success = datetime.now(timezone.utc).isoformat()
        self.last_error = None
        if targeted:
            self.targeted_searches += 1

    async def run(self):
        static_index = 0
        while True:
            try:
                self.wakeup.clear()
                try:
                    task = self.pending.get_nowait()
                    await self._search(task["query"], targeted=True)
                    self.pending.task_done()
                    await asyncio.sleep(1)
                    continue
                except asyncio.QueueEmpty:
                    pass
                try:
                    await asyncio.wait_for(self.wakeup.wait(), timeout=self.interval)
                    continue
                except asyncio.TimeoutError:
                    query = self.queries[static_index % len(self.queries)]
                    static_index += 1
                    await self._search(query)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.last_error = str(exc)[:300]
                log.warning("GDELT discovery failed: %s", exc)
                await asyncio.sleep(min(self.interval, 30))

    def status(self):
        return {
            "enabled": self.enabled, "last_success": self.last_success,
            "last_error": self.last_error, "discovered": self.discovered,
            "targeted_searches": self.targeted_searches,
            "pending_targeted_searches": self.pending.qsize(),
            "interval_seconds": self.interval,
        }
