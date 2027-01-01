from datetime import datetime, timezone

from market_radar.news_providers import normalize_gnews_article
from market_radar.cross_source import _timestamp


def test_gnews_article_keeps_publisher_and_original_url():
    item = normalize_gnews_article({
        "id": "provider-123",
        "title": "Central bank holds rates steady",
        "description": "The central bank left its policy rate unchanged.",
        "url": "https://publisher.example/news/rates",
        "publishedAt": "2027-01-01T12:00:00Z",
        "source": {"name": "Example News", "url": "https://publisher.example"},
    })
    assert item is not None
    assert item["source"] == "Example News"
    assert item["source_url"] == "https://publisher.example/news/rates"
    assert item["discovery_provider"] == "GNews"
    assert item["publication_time_type"] == "provider_reported"
    assert item["is_original_source"] is False
    assert item["published"] == "2027-01-01T12:00:00+00:00"


def test_gnews_rejects_missing_or_timezone_naive_publication_time():
    base = {"title": "A headline", "url": "https://publisher.example/story", "source": {"name": "Example"}}
    assert normalize_gnews_article(base) is None
    assert normalize_gnews_article({**base, "publishedAt": "2027-01-01T12:00:00"}) is None


def test_discovery_index_time_is_not_used_as_publisher_time():
    item = {
        "published": "2027-01-01T12:00:00+00:00",
        "discovery_timestamp": "2027-01-01T12:00:00+00:00",
        "publication_time_type": "discovery_indexed_at",
    }
    assert _timestamp(item) is None


def test_provider_reported_publication_time_is_usable():
    item = {"source_timestamp": "2027-01-01T12:00:00Z", "publication_time_type": "provider_reported"}
    assert _timestamp(item) == datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)


def test_gnews_quota_backoff_targets_next_utc_midnight():
    from market_radar.news_providers import seconds_until_utc_quota_reset

    now = datetime(2027, 1, 1, 23, 59, 30, tzinfo=timezone.utc)
    assert seconds_until_utc_quota_reset(now) == 60

