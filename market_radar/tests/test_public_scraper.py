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
