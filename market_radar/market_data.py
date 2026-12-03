"""Public Binance spot ticker stream. No API key required."""
import asyncio
import json
import logging

log = logging.getLogger("market_radar.market_data")
SYMBOLS = ("btcusdt", "ethusdt", "solusdt", "bnbusdt", "xrpusdt")
URL = "wss://stream.binance.com:9443/stream?streams=" + "/".join(f"{s}@ticker" for s in SYMBOLS)


async def market_ticker_stream(session, hub):
    delay = 1
    while True:
        try:
            async with session.ws_connect(URL, heartbeat=25, autoping=True, receive_timeout=60) as ws:
                log.info("Connected to Binance spot ticker stream")
                delay = 1
                async for msg in ws:
                    if msg.type == 1:
                        try:
                            data = json.loads(msg.data).get("data", {})
                            symbol = data.get("s")
                            if symbol not in {s.upper() for s in SYMBOLS}:
                                continue
                            await hub.publish("ticker", {
                                "symbol": symbol, "price": float(data.get("c") or 0),
                                "change_pct": float(data.get("P") or 0),
                                "high_24h": float(data.get("h") or 0),
                                "low_24h": float(data.get("l") or 0),
                                "quote_volume_24h": float(data.get("q") or 0),
                                "timestamp": int(data.get("E") or 0),
                            })
                        except Exception:
                            log.exception("Invalid Binance ticker payload")
                    elif msg.type in (2, 3):
                        break
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("Binance ticker stream disconnected: %s", exc)
        await asyncio.sleep(delay)
        delay = min(delay * 2, 60)
