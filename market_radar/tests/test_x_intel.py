from market_radar.x_intel import XIntel


def test_x_bridge_reports_error_when_latest_poll_failed_after_prior_success():
    bridge = XIntel(None, None, None)
    bridge.enabled = True
    bridge.template = "https://bridge.example/{handle}"
    bridge.handles = ["official"]
    bridge.last_success = "2026-12-04T18:00:00+00:00"
    bridge.last_error = "official: HTTP 503"
    status = bridge.status()
    assert status["state"] == "error"
    assert status["last_success"] == "2026-12-04T18:00:00+00:00"
    assert status["last_error"] == "official: HTTP 503"


def test_x_bridge_reports_connected_only_when_current_cycle_has_no_errors():
    bridge = XIntel(None, None, None)
    bridge.enabled = True
    bridge.template = "https://bridge.example/{handle}"
    bridge.handles = ["official"]
    bridge.last_success = "2026-12-04T18:00:00+00:00"
    bridge.last_error = None
    assert bridge.status()["state"] == "connected"


from market_radar.x_intel import _bridge_retry_delay


def test_x_bridge_429_uses_long_bounded_retry_after():
    assert _bridge_retry_delay(429) == 900
    assert _bridge_retry_delay(429, "3600") == 3600
    assert _bridge_retry_delay(429, "999999") == 21600


def test_x_bridge_blocked_endpoint_uses_six_hour_cooldown():
    assert _bridge_retry_delay(403) == 21600
    assert _bridge_retry_delay(404) == 21600



def test_social_statement_headline_preserves_words_and_adds_attribution():
    from market_radar.x_intel import attributed_statement_title

    statement = "JUST IN: Jupiter has life 🚀"
    headline = attributed_statement_title("elonmusk", statement, "x-official")
    assert headline == "“JUST IN: Jupiter has life 🚀” — @elonmusk says"
    assert attributed_statement_title("example.bsky.social", statement, "bluesky").endswith("— @example.bsky.social says")
    assert attributed_statement_title("elonmusk", statement, "x").endswith("— @elonmusk says")
