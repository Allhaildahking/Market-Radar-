# Market Radar

Market Radar is a source-attributed market-monitoring terminal. It collects public news and official announcements, tracks selected market data, and presents the information in a searchable live interface.

It is a developing project, **not an institutional newswire, exchange feed, broker terminal, or substitute for paid professional market-data services**. Coverage is limited to the sources and venues listed below. Feed refresh cadence, upstream delays, rate limits, outages and hosting constraints affect delivery.

## Product surface

- **Market news:** publisher RSS/Atom feeds, official announcements and selected public-source discovery.
- **Story intelligence:** rule-based impact screening, related coverage and conditional market-exposure context. Scores are screening priorities, not probabilities, forecasts or trade signals.
- **Economic calendar:** schedules parsed from official statistical agencies and central banks, with release results attached only when an official report provides them.
- **Market releases:** structured employment and macroeconomic figures extracted from source reports. Missing values remain unavailable; consensus is not invented.
- **Crypto liquidations:** observed forced-order events from Binance USD-M and Bybit public streams. This is partial venue coverage, not a complete market-wide liquidation total.
- **Market watch:** public Binance spot ticker updates and a separately sourced XAUUSD quote in the frontend.
- **Source health:** per-source checks, freshness and failure state where the upstream adapter exposes them.

## Architecture

```text
Publisher RSS / official schedules / permitted public adapters
                         |
                         v
              Async ingestion workers
                         |
           normalize / timestamp / dedupe
                         |
                         v
             Storage adapter (SQLite or PostgreSQL)
                         |
                classification / analysis
                         |
             +-----------+-----------+
             |                       |
             v                       v
       HTTP API + SSE            Telegram alerts
             |
             v
       Next.js terminal
```

The API and collectors currently run in the same Python process. The browser's SSE connection is a reader connection; closing a browser tab does not intentionally stop the server-side collectors. The browser reconnects when the page is reopened.

### Persistence backends

- **SQLite** is the default for local development when `DATABASE_URL` is empty. It uses WAL mode, indexed records and a serialized async write queue.
- **PostgreSQL** is selected when `DATABASE_URL` is set. The adapter uses psycopg 3 and a bounded connection pool. The Supabase migration creates a private `market_radar` schema for news/deduplication records, source state, calendar events and durable SSE replay events.
- PostgreSQL is intended for shared, persistent deployment storage. The application connects server-side; database credentials must never be exposed to the browser.
- The PostgreSQL adapter does not automatically import an existing SQLite database. Plan and verify any historical-data migration before switching a live deployment.

## Technology

- Frontend: Next.js 15, React 19, TypeScript
- Backend: Python 3.11+, aiohttp, asyncio
- Persistence: SQLite for local fallback; PostgreSQL via psycopg 3 when configured
- Delivery: Server-Sent Events with durable event IDs and bounded replay
- Optional alerts: Telegram Bot API
- CI: GitHub Actions, Python tests, dependency audits, TypeScript check and production build

## Local development

### Requirements

- Python 3.11+
- Node.js 20+
- npm

### Backend

    python -m venv .venv
    # macOS / Linux
    source .venv/bin/activate
    # Windows PowerShell
    .venv\\Scripts\\Activate.ps1

    pip install -r requirements.txt
    cp .env.example .env
    python -m market_radar

The API defaults to http://127.0.0.1:8080. Check `/health` for process status and source health. Without `DATABASE_URL`, the backend uses the local SQLite file configured by `DATABASE_PATH`.

### Frontend

In a second terminal:

    npm install
    NEXT_PUBLIC_MARKET_RADAR_API_URL=http://127.0.0.1:8080 npm run dev

Open http://localhost:3000.

For a local `.env.local`, set:

    NEXT_PUBLIC_MARKET_RADAR_API_URL=http://127.0.0.1:8080

## PostgreSQL / Supabase setup

PostgreSQL is optional. SQLite remains the local default.

1. Create a Supabase project and open **Direct → Connection string** (or the project's connection settings).
2. Select **Session pooler** and copy the PostgreSQL URI. Use the database password in the URI and keep SSL enabled (`sslmode=require`).
3. Apply `supabase/migrations/20261206061920_market_radar_storage_schema.sql` to the project using the Supabase SQL Editor or your migration workflow. The backend also performs idempotent schema initialization on startup.
4. Set `DATABASE_URL` on the backend/API service only. Do not prefix it with `NEXT_PUBLIC_`, commit it, or expose it to frontend code.
5. Restart the backend and confirm its logs report the PostgreSQL storage backend, then verify health and persisted records.

Use the Supabase **Session Pooler** URI for the hosted backend where a direct database connection is not suitable for the host's network. Never publish the connection string or database password.

The migration creates the `market_radar` schema and its tables. It revokes access from `PUBLIC`, `anon` and `authenticated`; the backend connects with the database role's credentials. The browser should continue to call the Market Radar API, not query these tables directly.

**Deployment note:** the PostgreSQL code and migration are present on this development branch. The hosted Render API must not be considered switched to PostgreSQL until its server-side `DATABASE_URL` is configured and the deployment is verified. Existing SQLite history is not automatically copied to PostgreSQL.

## Configuration

Copy `.env.example` to `.env` and set only the providers you intend to use.

| Setting | Purpose |
|---|---|
| `DATABASE_URL` | Optional PostgreSQL connection URI. When set, PostgreSQL is used instead of SQLite. Keep server-side only. |
| `DATABASE_PATH` | SQLite database file path used when `DATABASE_URL` is empty. |
| `POLL_INTERVAL_SECONDS` | RSS polling interval. The application enforces a 45-second minimum. |
| `REQUEST_TIMEOUT_SECONDS` | Upstream request timeout. |
| `MARKET_RADAR_CORS_ORIGINS` | Explicit comma-separated browser origins. Wildcard CORS is intentionally not enabled. |
| `INGEST_BEARER_TOKEN` | Optional secret for authenticated push ingestion. |
| `X_INTEL_ENABLED` | Enables the configured X RSS bridge. Disabled by default. |
| `X_RSS_BRIDGE_URL` | Permitted bridge URL template containing `{handle}`. |
| `X_OFFICIAL_HANDLES` | Accounts manually confirmed as official primary sources. |
| `GDELT_POLL_INTERVAL_SECONDS` | Secondary discovery polling interval. Respect public rate limits. |
| `PUBLIC_SCRAPE_INTERVAL_SECONDS` | Polite polling interval for supported public official indexes. |
| `WEBSOCKET_FEEDS` | Optional JSON configuration for permitted WebSocket providers. |

Read endpoints are public by default. CORS is a browser-origin policy, not authentication. Push ingestion requires the bearer token configured through `INGEST_BEARER_TOKEN`. Do not enable the optional read-token middleware for the browser terminal until a cookie/session or short-lived stream-ticket flow is implemented; native EventSource cannot attach a custom Authorization header.

Do not commit `.env`, API tokens, Telegram credentials, database URLs or provider secrets.

## API

| Endpoint | Description |
|---|---|
| `GET /health` | Process uptime, source state, stream status and latency metrics |
| `GET /api/news` | Persisted and enriched news records |
| `GET /api/stream` | Live SSE stream with replay IDs and gap notifications |
| `GET /api/history` | Bounded durable stream history |
| `GET /api/sources` | Source and adapter health |
| `GET /api/latency` | Recorded application latency metrics |
| `GET /api/calendar` | Validated economic calendar records |
| `GET /api/market-state` | Recent liquidation, summary and ticker snapshots |
| `POST /api/ingest` | Authenticated push ingestion when configured |

## Data integrity rules

1. Publisher publication time and local detection time are separate fields. Detection time is never substituted for a missing publication timestamp.
2. Source attribution does not mean independent verification. The UI must preserve that distinction.
3. Scheduled events and published results are different states.
4. Missing consensus, prices, values or source timestamps remain missing. The system does not fabricate them.
5. Market-impact scores are deterministic screening heuristics. They are not confidence probabilities, expected returns or directional trade instructions.
6. Liquidation totals represent only the exchanges and events actually observed.
7. A source marked healthy means its adapter recently responded; it does not prove that the publisher's entire output was received.

## Known limitations

- RSS delivery is bounded by the publisher's own update cadence. A 45-second poll does not make a publisher feed real-time.
- Some publishers block or rate-limit automated requests. One source failure should not stop the other collectors, but coverage can be incomplete.
- X ingestion depends on a configured permitted bridge. It is disabled by default and must not be presented as complete platform coverage.
- GDELT is a secondary discovery source and may rate-limit requests.
- Crypto liquidation streams cover supported public exchange feeds only.
- The API and collectors currently share one process. A separate worker is unsafe until the application is designed and tested for independent workers.
- Render Free uses an ephemeral filesystem. SQLite data can be lost on redeploy or instance replacement unless a persistent disk or external database is configured.
- A configured PostgreSQL database provides external persistence, but the Supabase Free project has no backup configured at present. Do not treat it as a backup or high-availability system.
- Free hosting can sleep or restart. It is not suitable for a guaranteed always-on, low-latency production feed.
- A PostgreSQL switch does not migrate existing SQLite records automatically.

## Operating principles

- Prefer primary publishers and official institutions.
- Keep source attribution and timestamps visible.
- Show stale, unavailable and degraded states honestly.
- Avoid changing navigation and workflows without a usability reason.
- Preserve historical records and replay gaps explicitly.
- Do not claim institutional-grade coverage until data licensing, redundancy, storage durability, monitoring and service-level objectives support that claim.
