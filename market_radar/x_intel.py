"""X intelligence through user-configured RSS bridges; no X API or login scraping."""
import asyncio,logging,os,feedparser
from .collector import normalize
log=logging.getLogger("market_radar.x")
class XIntel:
 def __init__(self,session,store,hub):
  self.session=session;self.store=store;self.hub=hub
  self.template=os.getenv("X_RSS_BRIDGE_URL","").strip()
  self.handles=[x.strip().lstrip("@") for x in os.getenv("X_WATCHLIST","").split(",") if x.strip()]
  self.enabled=bool(self.template and self.handles)
 async def run(self):
  if not self.enabled:
   log.warning("X bridge disabled; set X_RSS_BRIDGE_URL and X_WATCHLIST.");return
  while True:
   for handle in self.handles:
    try:
     async with self.session.get(self.template.format(handle=handle),headers={"User-Agent":"MarketRadar RSS reader"}) as r:
      r.raise_for_status(); parsed=feedparser.parse(await r.read())
     for entry in reversed(parsed.entries):
      item=normalize("X @"+handle,entry)
      if not item or self.store.has_seen(item["id"]):continue
      item.update({"category":"social","platform":"x","author":handle});self.store.save_item(item)
      await self.hub.publish("news",item)
    except Exception as e:log.warning("X bridge %s: %s",handle,e)
   await asyncio.sleep(30)
