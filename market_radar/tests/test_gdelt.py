import asyncio
from market_radar.gdelt import GDELTDiscovery

class Dummy:
    pass

def test_gdelt_targeted_search_queue_is_non_blocking():
    discovery = GDELTDiscovery(Dummy(), Dummy(), Dummy())
    accepted = discovery.enqueue({"id": "post-1", "title": "Federal Reserve announces emergency rate decision"})
    assert accepted is True
    queued = discovery.pending.get_nowait()
    assert queued["origin_id"] == "post-1"
    assert "Federal" in queued["query"]
    assert discovery.status()["pending_targeted_searches"] == 0

from market_radar.gdelt import parse_retry_after

def test_gdelt_retry_after_uses_long_cooldown_and_six_hour_cap():
    assert parse_retry_after("120") == 1800
    assert parse_retry_after("2") == 1800
    assert parse_retry_after("99999") == 21600
    assert parse_retry_after("invalid") == 1800


from datetime import datetime, timedelta, timezone


def test_gdelt_live_gate_rejects_undated_and_stale_items():
    discovery = GDELTDiscovery(Dummy(), Dummy(), Dummy())
    assert discovery._fresh_for_live_feed({"published": None}) is False
    stale = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
    assert discovery._fresh_for_live_feed({"published": stale}) is False
    assert discovery.rejected_undated == 1
    assert discovery.rejected_stale == 1


def test_gdelt_live_gate_accepts_recent_original_publication_timestamp():
    discovery = GDELTDiscovery(Dummy(), Dummy(), Dummy())
    recent = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    assert discovery._fresh_for_live_feed({"published": recent}) is True


def test_google_news_fallback_url_is_a_valid_public_rss_search():
    from market_radar.gdelt import google_news_url, yahoo_finance_url
    from urllib.parse import urlparse, parse_qs

    parsed = urlparse(google_news_url("bitcoin OR ethereum"))
    params = parse_qs(parsed.query)
    assert parsed.netloc == "news.google.com"
    assert params["q"] == ["bitcoin OR ethereum"]
    assert params["ceid"] == ["US:en"]

    yahoo = parse_qs(urlparse(yahoo_finance_url("bitcoin OR ethereum")).query)
    assert yahoo["s"] == ["BTC-USD,ETH-USD"]


def test_gdelt_health_reports_fallback_without_claiming_primary_is_healthy():
    discovery = GDELTDiscovery(Dummy(), Dummy(), Dummy())
    discovery.active_provider = "Yahoo Finance RSS"
    discovery.last_success = "2026-12-14T00:00:00+00:00"
    discovery.primary_status = "rate_limited"
    discovery.primary_last_error = "HTTP 429"
    status = discovery.status()
    assert status["state"] == "fallback_active"
    assert status["active_provider"] == "Yahoo Finance RSS"
    assert status["primary_status"] == "rate_limited"
    assert status["primary_last_error"] == "HTTP 429"



def test_publisher_rss_fallback_filters_unrelated_headlines():
    from market_radar.gdelt import publisher_rss_entries

    entries = [
        {"title": "Bitcoin rebounds as crypto markets recover", "summary": "Ethereum also gains."},
        {"title": "Local football club appoints new coach", "summary": "A sports update."},
    ]
    matched = publisher_rss_entries(entries, "BBC Business", "bitcoin OR ethereum")
    assert len(matched) == 1
    assert matched[0]["source"]["title"] == "BBC Business"



def test_fallback_source_uses_the_active_provider_when_rss_has_no_publisher():
    from market_radar.gdelt import entry_source

    assert entry_source({"title": "A market headline"}, "Yahoo Finance RSS") == "Yahoo Finance RSS"
    assert entry_source({"source": {"title": "BBC Business"}}, "Publisher RSS") == "BBC Business"


def test_rate_limited_google_fallback_is_cooled_down_while_yahoo_remains_available():
    import asyncio
    import time
    from market_radar.gdelt import FallbackRateLimited

    discovery = GDELTDiscovery(Dummy(), Dummy(), Dummy(), queries=["gold"])
    discovery.primary_cooldown_until = time.monotonic() + 60
    calls = {"google": 0, "yahoo": 0}

    async def google(_query):
        calls["google"] += 1
        raise FallbackRateLimited("Google News RSS", "7200")

    async def yahoo(_query):
        calls["yahoo"] += 1
        return [{"title": "Gold market update", "published": "2026-12-15T12:00:00Z"}]

    async def publish(_entries, _query, _provider):
        return 0

    discovery._fetch_google_news = google
    discovery._fetch_yahoo_finance = yahoo
    discovery._publish_entries = publish

    async def scenario():
        await discovery._search("gold")
        await discovery._search("gold")

    asyncio.run(scenario())
    assert calls["google"] == 1
    assert calls["yahoo"] == 2
    assert discovery.status()["fallback_cooldowns"]["Google News RSS"] > 7000
    assert discovery.status()["active_provider"] == "Yahoo Finance RSS"
