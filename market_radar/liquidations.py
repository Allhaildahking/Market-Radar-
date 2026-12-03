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


BYBIT_URL = "wss://stream.bybit.com/v5/public/linear"
BYBIT_SYMBOLS = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT",
                 "DOGEUSDT", "ADAUSDT", "LINKUSDT", "LTCUSDT", "BCHUSDT",
                 "AVAXUSDT", "SUIUSDT")


async def bybit_liquidation_stream(session, hub):
    """Supplement Binance with Bybit's public all-liquidation feed."""
    delay = 1
    topics = [f"allLiquidation.{symbol}" for symbol in BYBIT_SYMBOLS]
    while True:
        try:
            async with session.ws_connect(BYBIT_URL, heartbeat=25, autoping=True,
                                          receive_timeout=60) as ws:
                await ws.send_json({"op": "subscribe", "args": topics})
                log.info("Connected to Bybit liquidation stream (%s symbols)", len(topics))
                delay = 1
                async for msg in ws:
                    if msg.type == 1:
                        try:
                            payload = json.loads(msg.data)
                            if not str(payload.get("topic", "")).startswith("allLiquidation."):
                                continue
                            for order in payload.get("data", []):
                                symbol = str(order.get("s") or "")
                                qty = float(order.get("v") or 0)
                                price = float(order.get("p") or 0)
                                stamp = int(order.get("T") or payload.get("ts") or time.time() * 1000)
                                if not symbol or qty <= 0 or price <= 0:
                                    continue
                                side = "LONG LIQUIDATED" if order.get("S") == "Buy" else "SHORT LIQUIDATED"
                                await hub.publish("liquidation", {
                                    "id": f"bybit:{symbol}:{stamp}:{order.get('S')}:{qty}",
                                    "exchange": "BYBIT", "symbol": symbol, "side": side,
                                    "price": price, "quantity": qty,
                                    "notional_usd": round(price * qty, 2),
                                    "timestamp": stamp,
                                })
                        except (TypeError, ValueError, json.JSONDecodeError):
                            log.exception("Invalid Bybit liquidation payload")
                    elif msg.type in (2, 3):
                        break
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("Bybit liquidation stream disconnected: %s", exc)
        await asyncio.sleep(delay)
        delay = min(delay * 2, 60)
