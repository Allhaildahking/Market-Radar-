# Market Radar Terminal

The Market Radar interface connects to its data service whenever
`NEXT_PUBLIC_MARKET_RADAR_API_URL` is configured. Without that setting, the
interface displays its unconfigured/demo state rather than claiming to receive
live market data.

## Run the interface

- Node.js 20+
- `npm install`
- `npm run dev`
- Open `http://localhost:3000`

## Live backend integration

Set `NEXT_PUBLIC_MARKET_RADAR_API_URL` to the public base URL of the Market Radar
API (for example, `https://market-radar-api-240q.onrender.com`). The frontend
then reads:

- `GET /api/news` for persisted news stories
- `GET /api/calendar` for the independently persisted economic calendar
- `GET /api/market-state` for current ticker and liquidation snapshots
- `GET /api/sources` for source health
- `GET /api/stream` for server-sent live updates and replay-gap recovery

The backend persists news, calendar records and SSE event envelopes in
SQLite. The market-state endpoint rebuilds recent liquidation, summary and
ticker snapshots from event-type-scoped queries, so a high-volume ticker stream
does not crowd the latest liquidation summary out of the initial page load.
The in-memory EventHub remains the live fanout and short-term replay layer.

**Storage note:** the default database path is `data/market_radar.sqlite3`.
This improves recovery only while the SQLite file survives on the same
filesystem. Render Free services use ephemeral filesystems, so a redeploy or
instance replacement can still erase the database. Configure
`DATABASE_PATH` to a mounted persistent disk or move the store to an external
database before treating historical storage as durable across deployments.

## Terminal features

- News categories, search, importance threshold and Latest/Top sorting
- Custom feeds whose saved Boolean queries filter the live news stream
- Story detail drawer and locally persisted bookmarks/preferences
- Economic calendar, live releases, liquidations and tracker modules
- Dark/light theme and timezone selection

## Local development

Run the Python API separately with `python -m market_radar.runner`, then set
`NEXT_PUBLIC_MARKET_RADAR_API_URL` in the frontend environment before starting
Next.js. If no API URL is configured, the app intentionally shows its demo or
unconfigured state.

## Data integrity

The interface labels source timing and verification status separately. A
scheduled calendar event is not a reported result. Actual release values are
attached only when an official release parser provides them.
