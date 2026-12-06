from market_radar.market_data import next_reconnect_delay


def test_ticker_backoff_increases_after_short_connections():
    assert next_reconnect_delay(1, 3) == 2
    assert next_reconnect_delay(8, 12) == 16
    assert next_reconnect_delay(40, 5) == 60


def test_ticker_backoff_resets_only_after_a_stable_connection():
    assert next_reconnect_delay(32, 60) == 1
    assert next_reconnect_delay(32, 300) == 1


def test_ticker_backoff_increases_when_connection_never_opens():
    assert next_reconnect_delay(4, None) == 8
