# Market Radar

Market Radar is a dark, real-time-oriented market monitoring terminal for financial news, macroeconomic events and selected market data.

It is a developing project, not an institutional newswire, broker terminal or substitute for licensed market-data services. Coverage and delivery depend on upstream publishers, public endpoints, rate limits and hosting availability. RSS polling cannot guarantee sub-second delivery.

## What it does

- Collects financial headlines from configured publisher feeds and official sources.
- Tracks selected public-source announcements and source availability.
- Displays an economic calendar and published macroeconomic release information where source data is available.
- Presents selected crypto market activity, including liquidation data from supported public exchange streams.
- Displays market-watch information such as Bitcoin and XAUUSD when the configured data source is available.
- Stores collected records locally and exposes backend health information.
- Supports optional Telegram alerts.

Source health indicates whether an adapter is responding; it does not guarantee complete publisher coverage. Impact labels are screening aids, not trade signals or probability estimates.

## Project structure

- `app/` — Next.js App Router pages, terminal UI, data hooks and timezone utilities.
- `market_radar/` — Python API, RSS/X/GDELT collectors, calendar, market streams and storage.
- `market_radar/tests/` — backend adapter and integration tests.
- `tests/` — backend unit, storage and API regression tests.
- `.github/workflows/` — Python, PostgreSQL and frontend CI checks.
- `requirements.txt` — Python dependencies.
- `package.json` and `package-lock.json` — frontend scripts and locked dependencies.
- `.env.example` — backend configuration template.

## Requirements

- Python 3.11 or newer
- Node.js 20 or newer
- npm

## Run locally

### 1. Backend

Create and activate a virtual environment:

```bash
python -m venv .venv

# macOS / Linux
source .venv/bin/activate

# Windows PowerShell
.venv\\Scripts\\Activate.ps1
```

Install dependencies and create your local environment file:

```bash
pip install -r requirements.txt
cp .env.example .env
```

On Windows, copy `.env.example` to `.env` manually if `cp` is unavailable.

Start the backend:

```bash
python -m market_radar
```

The default backend address is `http://127.0.0.1:8080`. Check `http://127.0.0.1:8080/health` for its health response.

### 2. Frontend

Open a second terminal in the repository root:

```bash
npm install
NEXT_PUBLIC_MARKET_RADAR_API_URL=http://127.0.0.1:8080 npm run dev
```

Open `http://localhost:3000`.

For a persistent local frontend setting, put this in `.env.local`:

```dotenv
NEXT_PUBLIC_MARKET_RADAR_API_URL=http://127.0.0.1:8080
```

## Configuration

Copy `.env.example` to `.env` and configure only the integrations you intend to use.

| Variable | Purpose |
|---|---|
| `POLL_INTERVAL_SECONDS` | Publisher-feed polling interval. Faster polling cannot force publishers to refresh their feeds. |
| `REQUEST_TIMEOUT_SECONDS` | Timeout for upstream HTTP requests. |
| `MIN_ALERT_LEVEL` | Minimum alert level for Telegram delivery. |
| `BOOTSTRAP_SILENT` | Store the initial feed backlog without sending a flood of alerts. |
| `SEND_STARTUP_MESSAGE` | Send a startup message when Telegram delivery is configured. |
| `DATABASE_PATH` | Local SQLite database file path. |
| `TELEGRAM_BOT_TOKEN` | Optional Telegram bot token. Keep it secret. |
| `TELEGRAM_CHAT_ID` | Destination channel or chat for Telegram alerts. |
| `X_RSS_BRIDGE_URL` | Optional permitted RSS bridge URL template containing `{handle}`. |
| `X_WATCHLIST` | Comma-separated X accounts configured for monitoring. |
| `X_OFFICIAL_HANDLES` | Accounts manually verified as official primary sources. |
| `PUBLIC_SCRAPE_INTERVAL_SECONDS` | Polling interval for supported public announcement pages. |
| `GDELT_POLL_INTERVAL_SECONDS` | Secondary GDELT discovery polling interval. |
| `GDELT_TARGETED_INTERVAL_SECONDS` | Polling interval for targeted GDELT queries. |
| `MARKET_RADAR_CORS_ORIGINS` | Allowed browser origins for the API. Use explicit origins in production. |
| `INGEST_BEARER_TOKEN` | Optional secret for authenticated push ingestion. |

Never commit `.env`, bot tokens, database credentials or provider secrets. Do not expose server-side secrets through variables prefixed with `NEXT_PUBLIC_`.

## Storage and deployment

The current default storage is SQLite at `DATABASE_PATH`. SQLite is suitable for local development and testing.

Some hosting platforms use ephemeral filesystems. On those platforms, SQLite data may be lost when an instance is replaced or redeployed unless a persistent disk is attached. Confirm the hosting provider's storage behaviour before relying on stored history.

Do not assume a hosted service is using a persistent database unless its database configuration and runtime connection have been explicitly set and verified. A database change also requires a planned migration if existing records must be retained.

Free hosting may sleep, restart or impose request limits. It cannot provide a guaranteed always-on, low-latency market feed.

## Data integrity and limitations

- Publisher publication time and local detection time are different measurements.
- Missing timestamps, prices, consensus values and release figures must remain unavailable rather than being guessed.
- Economic calendar schedules and actual published results are separate pieces of information.
- X monitoring depends on a configured, permitted bridge and is not complete coverage of the platform.
- GDELT is a secondary discovery source and may rate-limit requests.
- Liquidation streams cover only the supported exchanges and public feeds being observed.
- A healthy adapter does not prove that every upstream item was received.
- Market-impact labels are heuristic classifications, not forecasts, confidence probabilities or directional trade instructions.

## Development checks

Frontend scripts currently defined in `package.json`:

```bash
npm run dev
npm run build
npm run start
```

Install Python dependencies with `pip install -r requirements.txt`. Run the repository's available backend tests from the project root when present.

## Security

- Keep credentials in environment variables or the hosting provider's secret store.
- Use explicit CORS origins in production.
- Protect any push-ingestion endpoint with a strong secret.
- Do not publish database URLs, API keys or Telegram bot tokens in issues, logs or screenshots.

## Trading disclaimer

Market Radar provides information, not financial advice or trade instructions. News can be incomplete, delayed, already priced in or quickly contradicted. Verify important announcements at the original source and assess live market conditions independently.
