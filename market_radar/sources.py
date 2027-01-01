"""Public publisher feeds for global markets, business, policy and digital assets.

Prefer publisher-owned RSS/Atom endpoints. Feed health is tracked independently;
one blocked publisher must not stop the rest of the collection pipeline.
"""

FEEDS = [
    {"name": "Federal Reserve", "url": "https://www.federalreserve.gov/feeds/press_all.xml", "fallback_feed_url": "https://www.federalreserve.gov/feeds/press_monetary.xml", "category": "central_bank", "is_original_source": True, "timeout_seconds": 12},
    {"name": "European Central Bank", "url": "https://www.ecb.europa.eu/rss/press.html", "category": "central_bank", "is_original_source": True},
    {"name": "Bank of England", "url": "https://www.bankofengland.co.uk/rss/news", "category": "central_bank", "is_original_source": True},
    {"name": "New York Fed Liberty Street Economics", "url": "https://libertystreeteconomics.newyorkfed.org/feed/", "category": "central_bank"},
    {"name": "FRED Blog", "url": "https://fred.stlouisfed.org/blog/rss", "category": "economic_data", "timeout_seconds": 12},
    {"name": "US SEC", "url": "https://www.sec.gov/news/pressreleases.rss", "category": "regulator", "is_original_source": True},
    # Official BLS feeds: direct primary-source releases, not media summaries.
    {"name": "US BLS Employment Situation", "url": "https://www.bls.gov/feed/empsit.rss", "fallback_feed_url": "https://blsmon1.bls.gov/feed/empsit.rss", "fallback_url": "https://www.bls.gov/news.release/empsit.nr0.htm", "category": "economic_data", "is_original_source": True},
    {"name": "US BLS CPI", "url": "https://www.bls.gov/feed/cpi.rss", "fallback_feed_url": "https://blsmon1.bls.gov/feed/cpi.rss", "category": "economic_data", "is_original_source": True},
    {"name": "US BLS CPI Latest Numbers", "url": "https://www.bls.gov/feed/cpi_latest.rss", "fallback_feed_url": "https://blsmon1.bls.gov/feed/cpi_latest.rss", "category": "economic_data", "is_original_source": True},
    {"name": "US BLS Employment Latest Numbers", "url": "https://www.bls.gov/feed/ces_latest.rss", "fallback_feed_url": "https://blsmon1.bls.gov/feed/ces_latest.rss", "category": "economic_data", "is_original_source": True},
    {"name": "US BLS PPI Latest Numbers", "url": "https://www.bls.gov/feed/ppi_latest.rss", "fallback_feed_url": "https://blsmon1.bls.gov/feed/ppi_latest.rss", "category": "economic_data", "is_original_source": True},
    {"name": "US BLS PPI", "url": "https://www.bls.gov/feed/ppi.rss", "fallback_feed_url": "https://blsmon1.bls.gov/feed/ppi.rss", "category": "economic_data", "is_original_source": True},
    {"name": "US BLS JOLTS", "url": "https://www.bls.gov/feed/jolts.rss", "fallback_feed_url": "https://blsmon1.bls.gov/feed/jolts.rss", "category": "economic_data", "is_original_source": True},
    {"name": "BBC World", "url": "https://feeds.bbci.co.uk/news/world/rss.xml", "category": "world_news"},
    {"name": "BBC Business", "url": "https://feeds.bbci.co.uk/news/business/rss.xml", "category": "business_news"},
    {"name": "Al Jazeera English", "url": "https://www.aljazeera.com/xml/rss/all.xml", "category": "world_news"},
    {"name": "The Guardian World", "url": "https://www.theguardian.com/world/rss", "category": "world_news"},
    {"name": "Deutsche Welle", "url": "https://rss.dw.com/xml/rss-en-all", "category": "world_news"},
    # High-volume publisher and secondary discovery feeds.
    {"name": "Daily Mail World & News", "url": "https://www.dailymail.co.uk/news/index.rss", "category": "world_news"},
    # CNN's legacy RSS feeds are stale. Google News is a secondary discovery layer.
    {"name": "CNN (Google News discovery)", "url": "https://news.google.com/rss/search?q=site%3Acnn.com+when%3A1d&hl=en-US&gl=US&ceid=US:en", "category": "world_news", "discovery_layer": "secondary", "publisher_from_entry": True, "poll_interval_seconds": 60},
    {"name": "Fox News (Google News discovery)", "url": "https://news.google.com/rss/search?q=site%3Afoxnews.com+when%3A1d&hl=en-US&gl=US&ceid=US:en", "category": "world_news", "discovery_layer": "secondary", "publisher_from_entry": True, "poll_interval_seconds": 60},
    {"name": "Reuters (Google News discovery)", "url": "https://news.google.com/rss/search?q=site%3Areuters.com+when%3A1d&hl=en-US&gl=US&ceid=US:en", "category": "world_news", "discovery_layer": "secondary", "publisher_from_entry": True, "poll_interval_seconds": 60},
    {"name": "Associated Press (Google News discovery)", "url": "https://news.google.com/rss/search?q=site%3Aapnews.com+when%3A1d&hl=en-US&gl=US&ceid=US:en", "category": "world_news", "discovery_layer": "secondary", "publisher_from_entry": True, "poll_interval_seconds": 60},
    {"name": "Axios (Google News discovery)", "url": "https://news.google.com/rss/search?q=site%3Aaxios.com+when%3A1d&hl=en-US&gl=US&ceid=US:en", "category": "world_news", "discovery_layer": "secondary", "publisher_from_entry": True, "poll_interval_seconds": 60},
    {"name": "Politico (Google News discovery)", "url": "https://news.google.com/rss/search?q=site%3Apolitico.com+when%3A1d&hl=en-US&gl=US&ceid=US:en", "category": "world_news", "discovery_layer": "secondary", "publisher_from_entry": True, "poll_interval_seconds": 60},
    {"name": "NPR News", "url": "https://feeds.npr.org/1001/rss.xml", "category": "world_news"},
    {"name": "CNBC Markets", "url": "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=15839069", "category": "markets_news"},
    {"name": "CNBC Economy", "url": "https://www.cnbc.com/id/20910258/device/rss/rss.html", "category": "markets_news"},
    {"name": "FXStreet", "url": "https://www.fxstreet.com/rss/news", "category": "markets_news"},
    {"name": "CNBC World", "url": "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100727362", "category": "world_news"},
    {"name": "Bloomberg Markets", "url": "https://feeds.bloomberg.com/markets/news.rss", "category": "markets_news", "timeout_seconds": 12},
    {"name": "MarketWatch", "url": "https://feeds.content.dowjones.io/public/rss/mw_topstories", "category": "markets_news"},
    {"name": "CoinDesk", "url": "https://www.coindesk.com/arc/outboundfeeds/rss/", "category": "crypto_media"},
    {"name": "Cointelegraph", "url": "https://cointelegraph.com/rss", "category": "crypto_media"},
]
