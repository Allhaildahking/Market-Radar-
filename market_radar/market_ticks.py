"""Normalization helpers for durable, minute-bucketed market quote snapshots."""
from datetime import datetime, timezone


def _positive_number(value):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if number > 0 else None


def _timestamp_ms(value):
    if isinstance(value, (int, float)):
        stamp = int(value)
        if stamp <= 0:
            return None
        return stamp * 1000 if stamp < 10**12 else stamp
    if isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return int(parsed.astimezone(timezone.utc).timestamp() * 1000)
        except (TypeError, ValueError, OverflowError):
            return None
    return None


def normalize_market_tick(quote, now_ms=None):
    """Return a validated DB row, bucketing observations to one sample per minute."""
    if not isinstance(quote, dict):
        return None
    symbol = str(quote.get("symbol") or quote.get("ticker") or "").strip().upper()
    if not symbol:
        return None

    bid = _positive_number(quote.get("bid"))
    ask = _positive_number(quote.get("ask"))
    price = _positive_number(quote.get("mid")) or _positive_number(quote.get("price"))
    if bid is not None and ask is not None:
        mid = (bid + ask) / 2
        price_basis = "MID"
    elif price is not None:
        mid = price
        price_basis = "INDEX" if symbol in {"US10Y", "DXY"} else "LAST_TRADE"
    else:
        return None

    timestamp = _timestamp_ms(
        quote.get("timestamp")
        or quote.get("source_timestamp")
        or quote.get("updatedAt")
        or quote.get("updated_at")
    )
    if timestamp is None:
        return None

    source = str(quote.get("source") or (
        "Binance Spot WebSocket" if symbol.endswith("USDT") else "unknown"
    ))[:120]
    venue = str(quote.get("venue") or (
        "Binance Spot" if symbol.endswith("USDT") else source
    ))[:80]
    quote_currency = str(quote.get("quote_currency") or (
        "USDT" if symbol.endswith("USDT") else "PCT" if symbol == "US10Y" else "USD"
    ))[:16]
    bucket_ms = (timestamp // 60_000) * 60_000
    ingested = int(now_ms if now_ms is not None else datetime.now(timezone.utc).timestamp() * 1000)

    return (
        symbol, venue, source, quote_currency, bucket_ms, ingested,
        price_basis, bid, ask, round(mid, 10),
    )


def normalize_market_ticks(quotes, now_ms=None):
    """Normalize a quote collection and deduplicate by its minute-bucket primary key."""
    rows = {}
    for quote in quotes or []:
        row = normalize_market_tick(quote, now_ms=now_ms)
        if row is not None:
            key = row[:5] + (row[6],)
            rows[key] = row
    return list(rows.values())
