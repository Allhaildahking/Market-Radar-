# Connector foundation

No paid news, X or market-data subscriptions are required for the adapters in this milestone.

## Backend and streaming
The backend exposes /api/news, /api/stream (Server-Sent Events), /api/sources and /health. RSS and social items publish through one event hub. EventSource reconnects automatically in the browser. Run the collector as an always-on process.

## X intelligence without an X API
X does not offer unrestricted free public timeline access. Configure X_RSS_BRIDGE_URL as a permitted RSS bridge URL template containing {handle}, and X_WATCHLIST as comma-separated public handles. Coverage, rate limits, availability and terms depend on that bridge. Direct scraping, login automation and access-control bypass are not used. The collector reports disabled until configured.

## Economic calendar
The initial adapter reads the official BLS release schedule and publishes candidate release events with source attribution. Actual, forecast and previous remain null unless a verified source supplies them. The HTML parser must be checked against current BLS markup before production use. Add separate official adapters for BEA, Census and central banks.

## Liquidations
Binance USD-M public force-order WebSocket is connected without credentials. Its all-market stream is sampled/aggregated and is not a complete exchange-wide tape. Other exchanges still need their own documented public streams and normalization adapters.

## Production notes
SQLite suits a single-instance prototype, not thousands of concurrent clients. Use a persistent database and pub/sub broker for horizontal scaling. Do not expose the collector health endpoint publicly without rate limiting.
