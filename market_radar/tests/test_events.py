from datetime import datetime, timezone

from market_radar.events import build_dedupe_key, canonicalize_url, market_event


def test_canonical_url_drops_tracking_and_normalizes_scheme_and_slashes():
    left = canonicalize_url("http://EXAMPLE.com/news/story/?utm_source=x&gclid=abc&id=7#top")
    right = canonicalize_url("https://example.com/news/story?id=7")
    assert left == right == "https://example.com/news/story?id=7"


def test_url_dedupe_key_is_shared_across_transports_and_sources():
    stamp = datetime(2026, 12, 5, 14, 0, 1, tzinfo=timezone.utc)
    first = market_event("breaking-ws", "ws", "Fed announces emergency rate decision",
                         "https://example.com/story?utm_source=ws", detected_at=stamp)
    second = market_event("publisher-rss", "rss", "Different syndicated title",
                          "http://EXAMPLE.com/story/", detected_at=stamp.replace(second=18))
    assert first.dedupe_key == second.dedupe_key


def test_headline_fallback_hash_is_normalized_and_utc_day_bucketed():
    stamp = datetime(2026, 12, 5, 14, 0, tzinfo=timezone.utc)
    first = build_dedupe_key("Fed: Announces Emergency Rate Decision!", None, stamp)
    second = build_dedupe_key(" fed announces emergency rate decision ", None, stamp)
    next_day = build_dedupe_key("Fed announces emergency rate decision", None,
                                stamp.replace(day=6))
    assert first == second
    assert first != next_day


def test_numeric_epoch_timestamps_are_normalized_to_utc():
    event = market_event("wire", "ws", "Market update", published_at=1796479200000)
    assert event.published_at is not None
    assert event.published_at.tzinfo == timezone.utc
