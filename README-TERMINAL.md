# Market Radar Terminal

The Market Radar interface connects to its API whenever
`NEXT_PUBLIC_MARKET_RADAR_API_URL` is configured. Without that setting, it
shows its unconfigured/demo state rather than claiming to receive live data.

## Run the interface

- Node.js 20+
- `npm install`
- `npm run dev`
- Open `http://localhost:3000`

## Live backend integration

Set `NEXT_PUBLIC_MARKET_RADAR_API_URL` to the public base URL of the Market Radar
API. The frontend reads persisted news, the economic calendar, market-state
snapshots, source health and the SSE stream with replay-gap recovery.

## Terminal features

- News categories, search, importance threshold and Latest/Top sorting
- Custom feeds with saved Boolean queries
- Story detail drawer and locally persisted bookmarks/preferences
- Economic calendar, published releases, liquidations and tracker modules
- Cross-asset public quote context for UUP USD ETF proxy, US 10-year yield, S&P 500/Nasdaq ETFs, GLD gold ETF proxy and Binance crypto
- Measured 5m/15m/60m price windows around verified release publication times when before/after quotes are available; observed movement is not causal attribution
- Light-only editorial presentation with warm paper surfaces and instrument typography
- Device-local timezone selection

## Data integrity

The interface distinguishes source timing and verification status. A scheduled
calendar event is not a reported result. Actual release values are attached only
when an official release parser provides them. Public-source coverage is
incomplete and does not guarantee sub-second delivery.

## Storage

SQLite is a local fallback. Render Free filesystems are ephemeral, so local
SQLite history is not durable across instance replacement or redeploy. PostgreSQL
is only active when the API service has a verified `DATABASE_URL` connection.
The Dossier foundation is not a complete user-facing feature until its API,
authentication integration and durable snapshot provider are implemented.
