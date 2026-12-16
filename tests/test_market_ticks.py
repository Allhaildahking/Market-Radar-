from market_radar.market_ticks import normalize_market_tick, normalize_market_ticks
from market_radar.storage import Store


def test_normalize_market_tick_buckets_timestamp_and_uses_usdt():
    row = normalize_market_tick({
        "symbol": "BTCUSDT",
        "price": 44250.25,
        "timestamp": 1797380434,
    }, now_ms=1797380499999)

    assert row is not None
    assert row[0] == "BTCUSDT"
    assert row[3] == "USDT"
    assert row[4] == 1797380400000
    assert row[6] == "LAST_TRADE"
    assert row[9] == 44250.25


def test_normalize_market_tick_rejects_missing_or_invalid_time():
    assert normalize_market_tick({"symbol": "BTCUSDT", "price": 100}) is None
    assert normalize_market_tick({
        "symbol": "BTCUSDT", "price": 100, "timestamp": "not-a-date"
    }) is None


def test_normalize_market_tick_uses_midpoint_when_bid_and_ask_exist():
    row = normalize_market_tick({
        "symbol": "SPY",
        "bid": 688.50,
        "ask": 688.60,
        "timestamp": "2026-12-16T00:20:00Z",
        "source": "Yahoo Finance",
    }, now_ms=1797380400000)

    assert row is not None
    assert row[6] == "MID"
    assert row[7:9] == (688.5, 688.6)
    assert row[9] == 688.55


def test_normalize_market_ticks_deduplicates_same_minute_key():
    quotes = [
        {"symbol": "BTCUSDT", "price": 100, "timestamp": 1797380434},
        {"symbol": "BTCUSDT", "price": 101, "timestamp": 1797380490},
    ]
    rows = normalize_market_ticks(quotes, now_ms=1797380499999)
    assert len(rows) == 1
    assert rows[0][9] == 101


def test_sqlite_store_persists_minute_bucketed_market_ticks(tmp_path):
    store = Store(tmp_path / "ticks.db")
    saved = store.save_market_tick_batch([
        {"symbol": "BTCUSDT", "price": 100, "timestamp": 1797380434},
        {"symbol": "ETHUSDT", "price": 10, "timestamp": 1797380434},
    ])

    assert saved == 2
    rows = store.db.execute(
        "SELECT symbol, quote_currency, mid FROM market_ticks ORDER BY symbol"
    ).fetchall()
    assert rows == [("BTCUSDT", "USDT", 100.0), ("ETHUSDT", "USDT", 10.0)]
    store.db.close()


def test_sqlite_market_tick_retention_removes_only_expired_snapshots(tmp_path):
    from datetime import datetime, timedelta, timezone

    store = Store(tmp_path / "tick-retention.db")
    now = datetime.now(timezone.utc)
    old_ms = int((now - timedelta(days=31)).timestamp() * 1000)
    fresh_ms = int(now.timestamp() * 1000)
    store.save_market_tick_batch([
        {"symbol": "OLDUSDT", "price": 100, "timestamp": old_ms},
        {"symbol": "NEWUSDT", "price": 101, "timestamp": fresh_ms},
    ])

    assert store.cleanup_market_ticks(30) == 1
    rows = store.db.execute("SELECT symbol FROM market_ticks").fetchall()
    assert rows == [("NEWUSDT",)]
    store.db.close()
