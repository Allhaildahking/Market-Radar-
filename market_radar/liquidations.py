"""Public Binance USD-M forced-order WebSocket adapter."""
import asyncio,json,logging,time
log=logging.getLogger("market_radar.liquidations")
URL="wss://fstream.binance.com/ws/!forceOrder@arr"
async def liquidation_stream(session,hub):
 delay=1
 while True:
  try:
   async with session.ws_connect(URL,heartbeat=25,autoping=True,receive_timeout=60) as ws:
    log.info("Connected to Binance force-order stream");delay=1
    async for msg in ws:
     if msg.type==1:
      try:
       payload=json.loads(msg.data);o=payload.get("o",{})
       qty=float(o.get("z") or o.get("q") or 0);price=float(o.get("ap") or o.get("p") or 0)
       event={"id":f"binance:{o.get('s')}:{o.get('T')}:{o.get('S')}","exchange":"BINANCE","symbol":o.get("s"),"side":"LONG LIQUIDATED" if o.get("S")=="SELL" else "SHORT LIQUIDATED","price":price,"quantity":qty,"notional_usd":round(price*qty,2),"timestamp":int(o.get("T") or time.time()*1000)}
       await hub.publish("liquidation",event)
      except Exception:log.exception("Invalid liquidation payload")
     elif msg.type in (2,3):break
  except asyncio.CancelledError:raise
  except Exception as e:log.warning("Binance stream disconnected: %s",e)
  await asyncio.sleep(delay);delay=min(delay*2,60)
