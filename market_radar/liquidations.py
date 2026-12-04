"""Public Binance USD-M and Bybit liquidation streams with rolling totals."""
import asyncio
import json
import logging
import time
from collections import deque

log = logging.getLogger("market_radar.liquidations")
URL = "wss://fstream.binance.com/ws/!forceOrder@arr"


def next_reconnect_delay(current_delay, connection_uptime):
    """Reset backoff only after a stable connection; flap loops keep backing off."""
    if connection_uptime is not None and connection_uptime >= 60:
        return 1
    return min(max(1, int(current_delay) * 2), 60)


def liquidation_side(exchange_side):
    """Map the exchange's closing order side to the position being liquidated.

    A SELL closes a long; a BUY closes a short. Both exchanges use this
    convention for their liquidation order side field.
    """
    side = str(exchange_side or "").strip().upper()
    if side == "SELL":
        return "LONG LIQUIDATED"
    if side == "BUY":
        return "SHORT LIQUIDATED"
    raise ValueError(f"Unknown liquidation order side: {exchange_side!r}")


class LiquidationTracker:
    """Shared rolling 30-minute totals across connected exchange feeds."""
    def __init__(self):
        self.window = deque()
        self.last_summary = 0.0
        self.sources = set()

    async def record(self, hub, event):
        stamp = int(event["timestamp"])
        self.window.append((stamp, event["side"], float(event["notional_usd"]), event["exchange"]))
        self.sources.add(event["exchange"])
        cutoff = int(time.time() * 1000) - 1800000
        while self.window and self.window[0][0] < cutoff:
            self.window.popleft()
        now = time.monotonic()
        if now - self.last_summary >= 2:
            longs = sum(v for _, side, v, _ in self.window if side == "LONG LIQUIDATED")
            shorts = sum(v for _, side, v, _ in self.window if side == "SHORT LIQUIDATED")
            venues = sorted({venue for _, _, _, venue in self.window})
            await hub.publish("liquidation_summary", {
                "window_minutes": 30,
                "exchange": " + ".join(venues) if venues else "CONNECTED VENUES",
                "sources": venues,
                "long_usd": round(longs, 2),
                "short_usd": round(shorts, 2),
                "total_usd": round(longs + shorts, 2),
                "events": len(self.window),
                "timestamp": int(time.time() * 1000),
            })
            self.last_summary = now


async def liquidation_stream(session, hub, tracker):
    delay = 1
    while True:
        connected_at = None
        try:
            async with session.ws_connect(URL, heartbeat=25, autoping=True, receive_timeout=60) as ws:
                connected_at = time.monotonic()
                log.info("Connected to Binance force-order stream")
                async for msg in ws:
                    if msg.type == 1:
                        try:
                            o = json.loads(msg.data).get("o", {})
                            qty = float(o.get("z") or o.get("q") or 0)
                            price = float(o.get("ap") or o.get("p") or 0)
                            notional = round(price * qty, 2)
                            stamp = int(o.get("T") or time.time() * 1000)
                            side = liquidation_side(o.get("S"))
                            event = {"id": f"binance:{o.get('s')}:{stamp}:{o.get('S')}",
                                "exchange": "BINANCE", "symbol": o.get("s"), "side": side,
                                "price": price, "quantity": qty, "notional_usd": notional, "timestamp": stamp}
                            await hub.publish("liquidation", event)
                            await tracker.record(hub, event)
                        except Exception:
                            log.exception("Invalid liquidation payload")
                    elif msg.type in (2, 3):
                        break
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("Binance stream disconnected: %s", exc)
        uptime = time.monotonic() - connected_at if connected_at is not None else None
        await asyncio.sleep(delay)
        delay = next_reconnect_delay(delay, uptime)


BYBIT_URL = "wss://stream.bybit.com/v5/public/linear"
BYBIT_SYMBOLS = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT",
                 "DOGEUSDT", "ADAUSDT", "LINKUSDT", "LTCUSDT", "BCHUSDT",
                 "AVAXUSDT", "SUIUSDT")


async def bybit_liquidation_stream(session, hub, tracker):
    """Supplement Binance with Bybit's public all-liquidation feed."""
    delay = 1
    topics = [f"allLiquidation.{symbol}" for symbol in BYBIT_SYMBOLS]
    while True:
        connected_at = None
        try:
            async with session.ws_connect(BYBIT_URL, heartbeat=25, autoping=True,
                                          receive_timeout=60) as ws:
                connected_at = time.monotonic()
                await ws.send_json({"op": "subscribe", "args": topics})
                log.info("Connected to Bybit liquidation stream (%s symbols)", len(topics))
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
                                side = liquidation_side(order.get("S"))
                                event = {
                                    "id": f"bybit:{symbol}:{stamp}:{order.get('S')}:{qty}",
                                    "exchange": "BYBIT", "symbol": symbol, "side": side,
                                    "price": price, "quantity": qty,
                                    "notional_usd": round(price * qty, 2),
                                    "timestamp": stamp,
                                }
                                await hub.publish("liquidation", event)
                                await tracker.record(hub, event)
                        except (TypeError, ValueError, json.JSONDecodeError):
                            log.exception("Invalid Bybit liquidation payload")
                    elif msg.type in (2, 3):
                        break
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("Bybit liquidation stream disconnected: %s", exc)
        uptime = time.monotonic() - connected_at if connected_at is not None else None
        await asyncio.sleep(delay)
        delay = next_reconnect_delay(delay, uptime)
