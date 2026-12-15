from datetime import datetime, timezone

from market_radar.market_reactions import calculate_market_reaction


def test_release_reaction_compares_pre_release_and_post_window_quotes():
    release = datetime(2026, 12, 15, 13, 30, tzinfo=timezone.utc).isoformat()
    release_ms = int(datetime.fromisoformat(release).timestamp() * 1000)
    history = [
        {"symbol": "USD_PROXY", "timestamp": release_ms - 60_000, "price": 100.0, "source": "Yahoo"},
        {"symbol": "USD_PROXY", "timestamp": release_ms + 360_000, "price": 99.5, "source": "Yahoo"},
        {"symbol": "BTCUSDT", "timestamp": release_ms - 30_000, "price": 90000.0, "source": "Binance"},
        {"symbol": "BTCUSDT", "timestamp": release_ms + 360_000, "price": 90900.0, "source": "Binance"},
    ]
    now = release_ms + 16 * 60 * 1000
    reaction = calculate_market_reaction(release, history, 300, now)
    assert reaction["status"] == "partial"
    assert reaction["assets"]["USD_PROXY"]["change_percent"] == -0.5
    assert reaction["assets"]["BTCUSDT"]["change_percent"] == 1.0
    assert "not causal attribution" in reaction["method"]


def test_reaction_requires_verified_release_time_and_pre_post_quotes():
    assert calculate_market_reaction(None, [], 300) is None
    release = "2026-12-15T13:30:00+00:00"
    release_ms = int(datetime.fromisoformat(release).timestamp() * 1000)
    assert calculate_market_reaction(release, [], 300, release_ms + 20 * 60 * 1000) is None
