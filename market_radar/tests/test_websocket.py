from datetime import datetime, timezone

from market_radar.collector import normalize
from market_radar.websocket import (
    event_from_ws_payload, load_websocket_feeds, next_reconnect_delay,
)


def test_websocket_event_maps_to_canonical_contract_and_matches_rss():
    ws_event = event_from_ws_payload("Exchange Wire", {
        "headline": "Fed announces emergency rate decision",
        "url": "https://example.com/story?utm_campaign=push",
        "published_at": "2026-12-05T14:00:00Z",
        "summary": "Official statement",
    })
    rss_item = normalize("Publisher RSS", {
        "title": "Fed announces emergency rate decision",
        "link": "http://example.com/story/",
        "published": "Sat, 05 Dec 2026 14:00:00 GMT",
    })
    assert ws_event is not None
    assert ws_event.transport == "ws"
    assert ws_event.source == "Exchange Wire"
    assert ws_event.dedupe_key == rss_item["dedupe_key"]


def test_websocket_config_rejects_non_websocket_urls():
    assert load_websocket_feeds("") == []
    assert load_websocket_feeds('[{"name":"bad","url":"https://example.com"}]') == []
    assert load_websocket_feeds('[{"name":"wire","url":"wss://example.com/ws"}]')[0]["name"] == "wire"


def test_websocket_reconnect_backoff_is_bounded():
    assert next_reconnect_delay(1.0, 0.2) == 1.2
    assert next_reconnect_delay(60.0, 0.5) == 30.0
