"""Public Binance USD-M and Bybit liquidation streams with rolling totals."""
import asyncio
import json
import logging
import math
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
    """Shared rolling 30-minute totals and explicit exchange-stream health."""
    def __init__(self):
        self.window = deque()
        self.last_summary = 0.0
        self.connected_sources = set()

    def set_connected(self, exchange, connected):
        if connected:
            self.connected_sources.add(str(exchange).upper())
        else:
            self.connected_sources.discard(str(exchange).upper())

    def restore(self, packets):
        """Restore the current 30-minute window from persisted liquidation events."""
        cutoff = int(time.time() * 1000) - 1800000
        restored = []
        for packet in packets or []:
            item = packet.get("data") or {}
            try:
                stamp = int(item["timestamp"])
                if stamp < 100_000_000_000:
                    stamp *= 1000
                side = str(item["side"])
                value = float(item["notional_usd"])
                exchange = str(item["exchange"])
                if (stamp >= cutoff and side in {"LONG LIQUIDATED", "SHORT LIQUIDATED"}
                        and math.isfinite(value) and value > 0 and exchange):
                    restored.append((stamp, side, value, exchange))
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
        self.window = deque(sorted(restored, key=lambda row: row[0]))
        self._prune()
        return len(self.window)

    def _prune(self):
        cutoff = int(time.time() * 1000) - 1800000
        if self.window and any(row[0] < cutoff for row in self.window):
            self.window = deque(row for row in self.window if row[0] >= cutoff)

    async def publish_summary(self, hub):
        self._prune()
        longs = sum(value for _, side, value, _ in self.window if side == "LONG LIQUIDATED")
        shorts = sum(value for _, side, value, _ in self.window if side == "SHORT LIQUIDATED")
        venues = sorted({venue for _, _, _, venue in self.window})
        connected = sorted(self.connected_sources)
        now_ms = int(time.time() * 1000)
        self.last_summary = time.monotonic()
        await hub.publish("liquidation_summary", {
            "window_minutes": 30,
            "exchange": " + ".join(venues) if venues else "No observed liquidation events",
            "sources": venues,
            "connected_sources": connected,
            "stream_status": "live" if connected else "reconnecting",
            "long_usd": round(longs, 2),
            "short_usd": round(shorts, 2),
            "total_usd": round(longs + shorts, 2),
            "events": len(self.window),
            "last_event_timestamp": max((stamp for stamp, _, _, _ in self.window), default=None),
            "timestamp": now_ms,
        })

    async def record(self, hub, event):
        try:
            stamp = int(event["timestamp"])
            side = str(event["side"])
            value = float(event["notional_usd"])
            exchange = str(event["exchange"])
        except (KeyError, TypeError, ValueError, OverflowError):
            return
        if side not in {"LONG LIQUIDATED", "SHORT LIQUIDATED"} or not math.isfinite(value) or value <= 0 or not exchange:
            return
        self.window.append((stamp, side, value, exchange))
        self._prune()
        if time.monotonic() - self.last_summary >= 15:
            await self.publish_summary(hub)

    async def run(self, hub, interval_seconds=15):
        """Publish a fresh status snapshot even when no liquidation trades occur."""
        while True:
            try:
                await self.publish_summary(hub)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("Liquidation health snapshot failed: %s", exc)
            await asyncio.sleep(max(1, interval_seconds))


async def liquidation_stream(session, hub, tracker):
    delay = 1
    while True:
        connected_at = None
        try:
            async with session.ws_connect(URL, heartbeat=25, autoping=True, receive_timeout=60) as ws:
                connected_at = time.monotonic()
                tracker.set_connected("BINANCE", True)
                log.info("Connected to Binance force-order stream")
                async for msg in ws:
                    if msg.type == 1:
                        try:
                            o = json.loads(msg.data).get("o", {})
                            qty = float(o.get("z") or o.get("q") or 0)
                            price = float(o.get("ap") or o.get("p") or 0)
                            symbol = str(o.get("s") or "")
                            if not symbol or not math.isfinite(qty) or not math.isfinite(price) or qty <= 0 or price <= 0:
                                continue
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
        finally:
            tracker.set_connected("BINANCE", False)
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
                tracker.set_connected("BYBIT", True)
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
                                if not symbol or not math.isfinite(qty) or not math.isfinite(price) or qty <= 0 or price <= 0:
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
        finally:
            tracker.set_connected("BYBIT", False)
        uptime = time.monotonic() - connected_at if connected_at is not None else None
        await asyncio.sleep(delay)
        delay = next_reconnect_delay(delay, uptime)
