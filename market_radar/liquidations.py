"""Public Binance USD-M forced-order WebSocket adapter and rolling totals."""
import asyncio
import json
import logging
import time
from collections import deque

log = logging.getLogger("market_radar.liquidations")
URL = "wss://fstream.binance.com/ws/!forceOrder@arr"


async def liquidation_stream(session, hub):
    delay = 1
    window = deque()
    last_summary = 0.0
    while True:
        try:
            async with session.ws_connect(URL, heartbeat=25, autoping=True, receive_timeout=60) as ws:
                log.info("Connected to Binance force-order stream")
                delay = 1
                async for msg in ws:
                    if msg.type == 1:
                        try:
                            o = json.loads(msg.data).get("o", {})
                            qty = float(o.get("z") or o.get("q") or 0)
                            price = float(o.get("ap") or o.get("p") or 0)
                            notional = round(price * qty, 2)
                            stamp = int(o.get("T") or time.time() * 1000)
                            side = "LONG LIQUIDATED" if o.get("S") == "SELL" else "SHORT LIQUIDATED"
                            event = {"id": f"binance:{o.get('s')}:{stamp}:{o.get('S')}",
                                "exchange": "BINANCE", "symbol": o.get("s"), "side": side,
                                "price": price, "quantity": qty, "notional_usd": notional, "timestamp": stamp}
                            window.append((stamp, side, notional))
                            cutoff = int(time.time() * 1000) - 1800000
                            while window and window[0][0] < cutoff:
                                window.popleft()
                            await hub.publish("liquidation", event)
                            now = time.monotonic()
                            if now - last_summary >= 2:
                                longs = sum(v for _, s, v in window if s == "LONG LIQUIDATED")
                                shorts = sum(v for _, s, v in window if s == "SHORT LIQUIDATED")
                                await hub.publish("liquidation_summary", {"window_minutes": 30,
                                    "exchange": "BINANCE USD-M", "long_usd": round(longs, 2),
                                    "short_usd": round(shorts, 2), "total_usd": round(longs + shorts, 2),
                                    "events": len(window), "timestamp": int(time.time() * 1000)})
                                last_summary = now
                        except Exception:
                            log.exception("Invalid liquidation payload")
                    elif msg.type in (2, 3):
                        break
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("Binance stream disconnected: %s", exc)
        await asyncio.sleep(delay)
        delay = min(delay * 2, 60)
