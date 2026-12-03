import asyncio,logging
from aiohttp import web,ClientSession,TCPConnector
from . import config
from .collector import Collector
from .sources import FEEDS
from .storage import Store
from .telegram import Telegram
from .stream import EventHub
from .x_intel import XIntel
from .calendar import bls_calendar
from .liquidations import liquidation_stream
from .api import build_app
logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log=logging.getLogger("market_radar")
async def run():
 store=Store(config.DATABASE_PATH);hub=EventHub()
 connector=TCPConnector(limit=30,ttl_dns_cache=300,keepalive_timeout=30)
 async with ClientSession(connector=connector) as session:
  telegram=Telegram(session,config.TELEGRAM_BOT_TOKEN,config.TELEGRAM_CHAT_ID)
  if config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID and config.SEND_STARTUP_MESSAGE:
   try:await telegram.startup()
   except Exception:log.exception("Telegram startup notification failed")
  collector=Collector(session,store,telegram,FEEDS,config.POLL_INTERVAL_SECONDS,config.REQUEST_TIMEOUT_SECONDS,config.MIN_ALERT_LEVEL,config.BOOTSTRAP_SILENT,hub)
  xintel=XIntel(session,store,hub)
  app=build_app(hub,store,collector,xintel);web_runner=web.AppRunner(app);await web_runner.setup()
  site=web.TCPSite(web_runner,config.HOST,config.PORT);await site.start()
  log.info("Market Radar API/SSE listening on %s:%s",config.HOST,config.PORT)
  tasks=[asyncio.create_task(collector.run_forever()),asyncio.create_task(xintel.run()),asyncio.create_task(bls_calendar(session,hub)),asyncio.create_task(liquidation_stream(session,hub))]
  try:await asyncio.gather(*tasks)
  finally:
   for task in tasks:task.cancel()
   await asyncio.gather(*tasks,return_exceptions=True);await web_runner.cleanup();store.close()
if __name__=="__main__":asyncio.run(run())
