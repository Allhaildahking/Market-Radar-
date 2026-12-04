from market_radar.public_scraper import SOURCES, extract_announcements

def test_official_page_scraper_extracts_only_matching_same_domain_announcement_links():
    source = next(item for item in SOURCES if item["name"] == "Federal Reserve")
    html = """
    <html><body>
      <a href="/newsevents/pressreleases/monetary20261203a.htm">Federal Reserve announces policy decision for December</a>
      <a href="https://example.com/newsevents/pressreleases/fake.htm">External copied announcement headline</a>
      <a href="/aboutthefed/contacts.htm">Contact the Federal Reserve</a>
      <a href="/newsevents/pressreleases/monetary20261203a.htm">Duplicate headline</a>
    </body></html>
    """
    items = extract_announcements(html, source["url"], source)
    assert len(items) == 1
    assert items[0]["title"].startswith("Federal Reserve announces")
    assert items[0]["link"].endswith("monetary20261203a.htm")


from datetime import datetime, timedelta, timezone
import asyncio

from market_radar.public_scraper import parse_announcement_detail, PublicAnnouncementScraper


def test_detail_parser_extracts_publisher_title_timestamp_and_article_text():
    html = """
    <html><head>
      <meta property="og:title" content="Policy decision announced">
      <meta property="article:published_time" content="2026-12-04T14:00:00Z">
    </head><body><article><h1>Policy decision</h1>
      <p>The committee announced its policy decision after reviewing inflation.</p>
    </article></body></html>
    """
    result = parse_announcement_detail(html, "https://www.federalreserve.gov/newsevents/pressreleases/test.htm")
    assert result["title"] == "Policy decision announced"
    assert result["published"] == "2026-12-04T14:00:00+00:00"
    assert "reviewing inflation" in result["summary"]


def test_detail_parser_does_not_invent_missing_publication_time():
    result = parse_announcement_detail(
        "<html><body><article><h1>Official announcement</h1><p>Text.</p></article></body></html>",
        "https://www.federalreserve.gov/newsevents/pressreleases/test.htm",
    )
    assert result["published"] is None


class _Store:
    def __init__(self):
        self.items = {}
    def has_seen(self, item_id):
        return item_id in self.items
    def save_item(self, item):
        self.items[item["id"]] = dict(item)
    def latest_items(self, limit=50):
        return list(self.items.values())[:limit]
    def update_item(self, item):
        self.items[item["id"]] = dict(item)


class _Hub:
    def __init__(self):
        self.events = []
    async def publish(self, event_type, payload):
        self.events.append((event_type, payload))


def test_new_fresh_official_detail_is_published_after_timestamp_validation():
    async def scenario():
        store, hub = _Store(), _Hub()
        scraper = PublicAnnouncementScraper(None, store, hub)
        published = datetime.now(timezone.utc) - timedelta(minutes=2)
        async def detail(*args):
            return {
                "title": "Federal Reserve announces a new policy decision",
                "published": published.isoformat(),
                "summary": "The Federal Reserve announced a policy decision after its meeting.",
                "url": "https://www.federalreserve.gov/newsevents/pressreleases/test.htm",
            }
        scraper._get_html = detail
        result = await scraper._process_new_announcement(
            next(source for source in SOURCES if source["name"] == "Federal Reserve"),
            {"title": "Federal Reserve announces a new policy decision",
             "link": "https://www.federalreserve.gov/newsevents/pressreleases/test.htm"},
        )
        assert result == "published"
        assert scraper.published == 1
        assert any(kind == "news" for kind, _ in hub.events)
        saved = next(iter(store.items.values()))
        assert saved["official_detail_fetched"] is True
        assert saved["verification_status"] == "OFFICIAL_PUBLISHER_PAGE"
    asyncio.run(scenario())


def test_old_official_detail_is_archived_not_published():
    async def scenario():
        store, hub = _Store(), _Hub()
        scraper = PublicAnnouncementScraper(None, store, hub)
        published = datetime.now(timezone.utc) - timedelta(days=4)
        async def detail(*args):
            return {
                "title": "Federal Reserve announces an older policy decision",
                "published": published.isoformat(),
                "summary": "Older official announcement.",
                "url": "https://www.federalreserve.gov/newsevents/pressreleases/old.htm",
            }
        scraper._get_html = detail
        result = await scraper._process_new_announcement(
            next(source for source in SOURCES if source["name"] == "Federal Reserve"),
            {"title": "Federal Reserve announces an older policy decision",
             "link": "https://www.federalreserve.gov/newsevents/pressreleases/old.htm"},
        )
        assert result == "stale"
        assert not hub.events
        assert next(iter(store.items.values()))["stale_archive"] is True
    asyncio.run(scenario())
