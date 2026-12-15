"""Measure observable cross-asset price changes around verified release times."""
import asyncio
import logging
from datetime import datetime, timezone

from .storage import write_store

log = logging.getLogger("market_radar.market_reactions")
WINDOWS = ((300, "5m"), (900, "15m"), (3600, "60m"))
EXPECTED_SYMBOLS = ("USD_PROXY", "US10Y", "SPY", "QQQ", "GOLD_ETF", "BTCUSDT")


def _stamp(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return int(parsed.timestamp() * 1000)
    except (TypeError, ValueError, OverflowError):
        return None


def calculate_market_reaction(release_time, ticker_history, window_seconds, now_ms=None):
    """Compare the last pre-release quote with a quote near the requested window."""
    release_ms = _stamp(release_time)
    if release_ms is None:
        return None
    now_ms = now_ms or int(datetime.now(timezone.utc).timestamp() * 1000)
    target_ms = release_ms + int(window_seconds) * 1000
    if now_ms < target_ms + 10 * 60 * 1000:
        return None
    history = list(ticker_history or [])
    assets = {}
    for symbol in EXPECTED_SYMBOLS:
        rows = [row for row in history if row.get("symbol") == symbol]
        before = [row for row in rows if release_ms - 15 * 60 * 1000 <= int(row.get("timestamp") or 0) <= release_ms]
        after = [row for row in rows if target_ms <= int(row.get("timestamp") or 0) <= target_ms + 10 * 60 * 1000]
        if not before or not after:
            continue
        left = max(before, key=lambda row: int(row["timestamp"]))
        right = min(after, key=lambda row: int(row["timestamp"]))
        start, end = float(left["price"]), float(right["price"])
        if start <= 0 or end <= 0:
            continue
        assets[symbol] = {
            "before": start,
            "after": end,
            "change_percent": round((end - start) / start * 100, 4),
            "before_timestamp": left["timestamp"],
            "after_timestamp": right["timestamp"],
            "source": right.get("source") or left.get("source") or "unknown",
        }
    if not assets:
        return None
    return {
        "window_seconds": int(window_seconds),
        "release_published_at": datetime.fromtimestamp(release_ms / 1000, timezone.utc).isoformat(),
        "measured_at": datetime.fromtimestamp(now_ms / 1000, timezone.utc).isoformat(),
        "status": "measured" if len(assets) == len(EXPECTED_SYMBOLS) else "partial",
        "observed_assets": len(assets),
        "expected_assets": list(EXPECTED_SYMBOLS),
        "assets": assets,
        "method": "last quote at or before release vs first quote at or after window; not causal attribution",
        "disclaimer": "Observed price movement only. Other news, liquidity and market hours can affect the move.",
    }


async def market_reaction_worker(hub, store=None, interval_seconds=60):
    """Attach measured 5m/15m/60m cross-asset windows to published calendar releases."""
    while True:
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        history = tuple(getattr(hub, "ticker_history", ()))
        for event in tuple(getattr(hub, "calendar_events", {}).values()):
            release_time = event.get("release_published_at")
            if not release_time:
                continue
            reactions = dict(event.get("market_reactions") or {})
            changed = False
            for seconds, label in WINDOWS:
                if label in reactions:
                    continue
                reaction = calculate_market_reaction(release_time, history, seconds, now_ms)
                if reaction:
                    reactions[label] = reaction
                    changed = True
            if changed:
                event["market_reactions"] = reactions
                await write_store(store, "save_calendar_event", event)
                await hub.publish("calendar", event)
                log.info("Measured cross-asset market reaction for %s: windows=%s", event.get("title"), sorted(reactions))
        await asyncio.sleep(max(30, int(interval_seconds)))
