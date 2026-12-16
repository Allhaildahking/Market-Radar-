# Market Radar

Market Radar is a financial-market monitoring workspace for news, macroeconomic events, selected market data, source health, and optional Telegram alerts.

It is an **institutional-style monitoring interface**, not an institutional-grade newswire, broker terminal or substitute for licensed market-data services. Coverage and delivery depend on upstream publishers, public endpoints, rate limits and hosting availability. RSS polling cannot guarantee sub-second delivery.

## What it does

- Collects financial headlines from configured publisher feeds and official sources.
- Tracks selected public-source announcements and source availability.
- Displays an economic calendar and published macroeconomic release information when source data is available.
- Presents selected crypto market activity, including liquidation data from supported public exchange streams.
- Displays selected market-watch information such as Bitcoin and XAUUSD when configured data sources are available.
- Stores collected records and serves live updates through the API and event stream.
- Supports optional Telegram alerts with durable queuing and retry when the configured storage backend supports it.

Impact labels are screening aids, not trade signals, forecasts or probability estimates. Source health indicates adapter responsiveness, not complete coverage.

## Product interface

The terminal uses a light-only editorial system: warm paper surfaces, restrained borders, serif headlines and precise numeric typography. There is no dark-mode setting.

## Project structure

- `app/` — Next.js App Router, terminal UI, hooks and timezone utilities.
- `market_radar/` — Python API, collectors, market streams, calendar, intelligence and storage.
- `market_radar/tests/` and `tests/` — backend tests.
- `migrations/` — explicit PostgreSQL and SQLite migration scripts.
- `.github/workflows/` — CI checks.
- `requirements.txt` — Python dependencies.
- `package.json` — frontend dependencies and scripts.
- `.env.example` — backend configuration template.

## Requirements

- Python 3.11 or newer
- Node.js 20 or newer
- npm

## Run locally

### Backend

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python -m market_radar
```

The backend defaults to `http://127.0.0.1:8080`. Check `/health` for service health.

### Frontend

```bash
npm install
NEXT_PUBLIC_MARKET_RADAR_API_URL=http://127.0.0.1:8080 npm run dev
```

Open `http://localhost:3000`.

## Storage and deployment

SQLite is available as a local fallback. The production API uses Neon PostgreSQL 17 through `DATABASE_URL`. The local SQLite backend is a development fallback only. The API startup verifies and applies the versioned intelligence migration; applied migration checksums are recorded so edited historical migrations fail closed.

Render free services may sleep and use ephemeral filesystems. Local SQLite data on an ephemeral filesystem is not durable across instance replacement or redeploy. The production database has a rolling seven-day retention policy for SSE replay events; news, calendar, and alert records are retained separately. A manual Neon snapshot was created during the December 16, 2026 hardening work. Automatic Neon snapshot scheduling is not enabled for the current project, so a manual snapshot is still required before risky schema changes until an automated offsite backup path is configured. Neon point-in-time history currently covers six hours.

## Data integrity and limitations

- Publisher publication time and local detection time are different measurements.
- Missing timestamps, prices, consensus values and release figures remain unavailable rather than being guessed.
- Economic calendar schedules and actual published results are separate.
- X monitoring depends on a configured, permitted bridge and is not complete platform coverage.
- GDELT is a secondary discovery source and may rate-limit requests.
- Liquidation streams cover only supported exchanges and public feeds, not the entire market.
- A healthy adapter does not prove that every upstream item was received.
- Market-impact labels are heuristic classifications, not directional trade instructions.

## Development checks

```bash
python -m pytest -q
npm install
npm audit --audit-level=moderate
npx tsc --noEmit
npm run build
```

## Security

- Keep credentials in environment variables or the hosting provider's secret store.
- Use explicit CORS origins in production.
- Protect push-ingestion endpoints with a strong bearer token.
- Do not commit `.env`, bot tokens, database credentials or provider secrets.
- Private user records must use verified server-side identity and user-scoped queries.

## Trading disclaimer

Market Radar provides information, not financial advice or trade instructions. News can be incomplete, delayed, already priced in or quickly contradicted. Verify important announcements at the original source and assess live market conditions independently.
