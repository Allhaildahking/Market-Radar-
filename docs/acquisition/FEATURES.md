# Market Radar — Feature Inventory

This inventory separates capabilities visible in the current source tree from unfinished or externally dependent areas.

## Implemented in the codebase

### News terminal
- Story list with category filters, search, importance threshold, and latest/top sorting.
- Story detail drawer with source attribution, source URL, related coverage, verification status, and impact breakdown fields.
- Bookmark interaction in the browser UI.
- Retention cap in the browser stream of 200 stories.
- New-story updates delivered through Server-Sent Events.
- Source and publication metadata displayed with story records.

### Ingestion and persistence
- Concurrent asynchronous publisher-feed collection.
- Feed normalization, classification, deduplication, and SQLite persistence.
- Source-specific health/status reporting.
- RSS/Atom conditional request support in the collector.
- Configurable source polling, request timeouts, and alert thresholds.

### Market and macro context
- Economic calendar endpoint and browser display.
- Public crypto ticker stream.
- Binance and Bybit liquidation ingestion paths.
- Market-state endpoint for calendar, tickers, and liquidation summaries.
- GDELT discovery worker.
- Public announcement/page scraper.
- X watchlist ingestion through configured RSS bridges, with source timestamps and headline rewriting.

### Interface
- Next.js / React / TypeScript application.
- Responsive desktop and mobile navigation.
- Dark/light appearance toggle.
- Source-health panel.
- Story detail and source-link interactions.
- Navigation entries for News Terminal, Economic Calendar, Live Releases, Crypto Liquidations, Bitcoin Halving, and U.S. Debt.

## Partial, limited, or dependent on external services

- Live news freshness depends on upstream publisher feeds and their refresh cadence.
- X ingestion is an RSS-bridge approach, not a direct official X API connection; availability depends on the bridge and watchlist configuration.
- GDELT may rate-limit or return incomplete results.
- Official-source scraping is limited by publisher site changes and access controls.
- Crypto liquidations are exchange-specific, not a complete market-wide liquidation total.
- Calendar coverage and release actuals depend on upstream data providers.
- The interface's SSE timing measures backend-to-browser delivery, not source-to-terminal latency.
- Story verification metadata is only as strong as the source data and verification pipeline that populated it.

## Not complete or not established as production-ready

- Custom feed creation currently stores UI state locally; the query is not executed by a backend search service and is not durably persisted.
- No complete market-wide newswire coverage is claimed.
- No guaranteed sub-second source detection is claimed.
- No broker execution, trade recommendations, or portfolio management is included.
- No customer accounts, billing, or multi-tenant access control is established by this audit.
- No paying customers, revenue, retention, or usage analytics were verified.
- The live demo and screenshots still require a fresh successful verification.

## Buyer acceptance tests

A prospective buyer should be able to:
1. Open the demo and see a clear connection state.
2. Open a story and follow its original source.
3. Confirm the source-health panel reports individual upstream status.
4. Observe a new event arrive over SSE.
5. Verify that old stories persist after a browser refresh.
6. Confirm the calendar and crypto modules show source timestamps and caveats.
7. Disable or break one upstream provider and confirm the rest of the service remains observable.
