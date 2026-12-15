from market_radar.collector import clean_text, normalize

def test_clean_text_collapses_whitespace_and_html():
    assert clean_text("<b>Fed</b>   signals\n patience") == "Fed signals patience"

def test_normalize_keeps_original_link_and_classification():
    item = normalize("Test Publisher", {
        "title": "Bitcoin ETF sees major inflows",
        "summary": "<p>Fresh market data</p>",
        "link": "https://example.com/story",
    })
    assert item is not None
    assert item["link"] == "https://example.com/story"
    assert "CRYPTO" in item["assets"]
    assert item["source"] == "Test Publisher"


from market_radar.collector import published_is_fresh
from datetime import datetime, timezone, timedelta


def test_published_is_fresh_rejects_missing_and_old_timestamps():
    assert not published_is_fresh(None)
    assert not published_is_fresh((datetime.now(timezone.utc) - timedelta(days=3)).isoformat())
    assert published_is_fresh(datetime.now(timezone.utc).isoformat())



def test_display_category_separates_macro_business_and_world_sources():
    from market_radar.collector import display_category

    assert display_category({"category": "economic_data"}) == "Macro"
    assert display_category({"category": "central_bank"}) == "Macro"
    assert display_category({"category": "regulator"}) == "Macro"
    assert display_category({"category": "business_news"}) == "Business"
    assert display_category({"category": "world_news"}) == "News"
    assert display_category({"category": "crypto_media"}) == "Crypto"
    assert display_category({"category": "markets_news"}, ["EQUITIES"]) == "Stocks"


def test_rss_retry_after_honors_rate_limit_cooldown_and_http_dates():
    from datetime import datetime, timedelta, timezone
    from email.utils import format_datetime
    from market_radar.collector import retry_after_seconds

    assert retry_after_seconds("60", fallback=900, minimum=900, maximum=21600) == 900
    assert retry_after_seconds("invalid", fallback=900, minimum=900, maximum=21600) == 900
    future = datetime.now(timezone.utc) + timedelta(hours=2)
    delay = retry_after_seconds(format_datetime(future), fallback=900, minimum=900, maximum=21600)
    assert 7140 <= delay <= 7200



def test_updated_timestamp_is_never_misrepresented_as_original_publication_time():
    from market_radar.collector import normalize

    item = normalize("Test Publisher", {
        "title": "Central bank publishes research note",
        "updated": "Sat, 05 Dec 2026 12:00:00 GMT",
        "link": "https://example.com/research",
    })

    assert item is not None
    assert item["published"] is None
    assert item["updated_at"] == "2026-12-05T12:00:00+00:00"
    assert item["delay"] is None


def test_original_publication_and_update_timestamps_remain_separate():
    from market_radar.collector import normalize

    item = normalize("Test Publisher", {
        "title": "Central bank publishes research note",
        "published": "Sat, 05 Dec 2026 10:00:00 GMT",
        "updated": "Sat, 05 Dec 2026 12:00:00 GMT",
        "link": "https://example.com/research",
    })

    assert item is not None
    assert item["published"] == "2026-12-05T10:00:00+00:00"
    assert item["updated_at"] == "2026-12-05T12:00:00+00:00"


def test_normalize_discards_non_http_or_hostless_source_links():
    unsafe = normalize("Test Publisher", {
        "title": "Untrusted link should not become a clickable source",
        "link": "javascript:alert(1)",
    })
    hostless = normalize("Test Publisher", {
        "title": "Hostless link should not become a clickable source",
        "link": "https://",
    })

    assert unsafe is not None and unsafe["link"] == ""
    assert hostless is not None and hostless["link"] == ""


def test_bls_html_fallback_extracts_actuals_when_page_has_an_unrelated_pre_block(monkeypatch):
    from market_radar.collector import parse_bls_release_html

    monkeypatch.setattr("market_radar.collector.published_is_fresh", lambda *args, **kwargs: True)
    html = """
    <html><body>
      <pre>Unrelated page navigation and formatting text.</pre>
      <h1>Employment Situation Summary</h1>
      <p>Transmission of material in this news release is embargoed until
      8:30 a.m. (ET) Friday, December 4, 2026</p>
      <h2>THE EMPLOYMENT SITUATION - NOVEMBER 2026</h2>
      <p>Total nonfarm payroll employment was essentially unchanged in November (-6,000),
      and the unemployment rate changed little at 4.0 percent.</p>
      <p>In November, average hourly earnings for all employees on private nonfarm payrolls
      increased by 8 cents, or 0.2 percent, to $38.10.</p>
      <p>The change in total nonfarm payroll employment for September was revised down by
      57,000, from +60,000 to +3,000.</p>
    </body></html>
    """

    item = parse_bls_release_html(html)

    assert item is not None
    assert item["title"] == "The Employment Situation - November 2026"
    assert item["published"] == "2026-12-04T13:30:00+00:00"
    assert item["release_metrics"]["nonfarm_payroll_change"] == -6000
    assert item["release_metrics"]["unemployment_rate_percent"] == 4.0
    assert item["release_metrics"]["average_hourly_earnings_usd"] == 38.1
    assert item["release_metrics"]["revisions"][0]["revised"] == 3000



def test_normalize_records_publication_fetch_and_first_seen_timestamps():
    from datetime import datetime, timezone
    from market_radar.collector import normalize

    fetched = "2026-12-14T20:55:00+00:00"
    item = normalize("Reuters", {
        "title": "Federal Reserve cuts policy rates unexpectedly after emergency meeting",
        "link": "https://www.reuters.com/markets/example",
        "published": "Mon, 14 Dec 2026 20:54:00 GMT",
        "published_parsed": datetime(2026, 12, 14, 20, 54, tzinfo=timezone.utc).timetuple(),
    }, fetched_at=fetched)
    assert item is not None
    stamps = item["timestamps"]
    assert stamps["published"] == "2026-12-14T20:54:00+00:00"
    assert stamps["fetched"] == fetched
    assert stamps["first_seen"]
    assert stamps["classified"]
