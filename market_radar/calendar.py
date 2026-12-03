"""Official BLS release schedule adapter. Values are never fabricated."""
import asyncio,logging,re
from datetime import datetime,timezone
from html import unescape
log=logging.getLogger("market_radar.calendar")
URL="https://www.bls.gov/schedule/news_release/"
async def bls_calendar(session,hub):
 delay=300
 published_ids=set()
 while True:
  try:
   async with session.get(URL,headers={"User-Agent":"MarketRadar/1.0"}) as r:r.raise_for_status();html=await r.text()
   html=re.sub(r"<(script|style).*?</\1>"," ",html,flags=re.I|re.S)
   rows=re.findall(r"<tr[^>]*>(.*?)</tr>",html,flags=re.I|re.S)
   for row in rows:
    cells=re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>",row,flags=re.I|re.S)
    vals=[" ".join(unescape(re.sub(r"<[^>]+>"," ",c)).split()) for c in cells]
    vals=[v for v in vals if v]
    if len(vals)<2:continue
    title=vals[-1][:180];low=title.lower()
    if not any(k in low for k in ("consumer price","employment","producer price","jobless","retail sales","gross domestic","import","export")):continue
    event_id="bls:"+":".join(vals[:2])+":"+title
    if event_id in published_ids:continue
    published_ids.add(event_id)
    await hub.publish("calendar",{"id":event_id,"title":title,"date_text":" ".join(vals[:-1]),"country":"US","source":"US Bureau of Labor Statistics","source_url":URL,"actual":None,"forecast":None,"previous":None,"impact":"HIGH" if any(k in low for k in ("consumer price","employment","producer price")) else "MEDIUM","fetched_at":datetime.now(timezone.utc).isoformat(),"verified":True})
   delay=3600
  except asyncio.CancelledError:raise
  except Exception as e:log.warning("BLS calendar failed: %s",e);delay=min(delay*2,3600)
  await asyncio.sleep(delay)
