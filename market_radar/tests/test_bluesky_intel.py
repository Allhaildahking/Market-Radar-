from market_radar.bluesky_intel import normalize_bluesky_post


def test_bluesky_post_preserves_original_timestamp_and_attribution():
    post = {
        "uri": "at://did:plc:abc/app.bsky.feed.post/xyz",
        "author": {"handle": "macro.example"},
        "record": {
            "text": "Bitcoin markets react to Federal Reserve rate decision",
            "createdAt": "2026-12-13T10:15:00Z",
        },
    }
    item = normalize_bluesky_post(post)
    assert item is not None
    assert item["platform"] == "bluesky"
    assert item["author"] == "macro.example"
    assert item["published"] == "2026-12-13T10:15:00+00:00"
    assert item["timestamp_type"] == "original_post_created_at"
    assert item["link"] == "https://bsky.app/profile/macro.example/post/xyz"


def test_bluesky_post_without_original_timestamp_is_rejected():
    post = {
        "uri": "at://did:plc:abc/app.bsky.feed.post/xyz",
        "author": {"handle": "macro.example"},
        "indexedAt": "2026-12-13T10:15:00Z",
        "record": {"text": "Bitcoin market update"},
    }
    assert normalize_bluesky_post(post) is None
