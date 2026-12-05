# Market Radar — Technical Handover

## Repository layout

- `app/`: Next.js application, route shell, terminal UI, styles, and module views.
- `market_radar/`: Python ingestion service, API, source adapters, classifiers, storage, and tests.
- `tests/`: additional backend-facing tests.
- `.github/workflows/`: CI workflow.
- `.env.example`: configuration template.
- `Dockerfile` and `docker-compose.yml`: container-oriented deployment scaffolding.

## Runtime components

### Frontend
- Next.js 15
- React 19
- TypeScript
- lucide-react icon package
- Browser REST requests for initial state and EventSource for streaming updates

The terminal requests story history and market state, then opens an SSE connection to receive news, story updates, calendar events, liquidation events, tickers, and liquidation summaries.

### Backend
- Python asynchronous service
- aiohttp HTTP server
- feedparser for feed ingestion
- BeautifulSoup for public-page extraction
- SQLite event storage
- asyncio tasks for independent data workers

The runner starts the API and the ingestion workers in one process. Workers include RSS collection, X bridge monitoring, GDELT discovery, public announcement scraping, economic-calendar updates, liquidation streams, and market ticker streams.

## Data flow

1. Source adapters fetch public feed, official-source, or exchange data.
2. Normalization maps source records into a common event shape.
3. Classification and impact scoring add categories, assets, and importance metadata.
4. The storage layer deduplicates and persists supported events.
5. The API exposes REST endpoints for history, market state, calendar, source health, and related data.
6. The EventHub publishes updates to connected browsers through SSE.
7. The frontend maps event payloads into terminal story, calendar, ticker, and liquidation state.

## Local setup

### Backend

Use Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python -m market_radar
```

### Frontend

Use Node.js 20 or newer.

```bash
npm install
npm run dev
```

Configure the frontend's backend base URL to point at the local API service. Do not point it at the Next.js frontend proxy or create a request loop.

## Configuration and secrets

Review `.env.example` and the source configuration module before deployment. All tokens and provider credentials must be supplied through environment variables or the hosting provider's secret store. Never include live secrets in the buyer package, screenshots, logs, or repository history.

A buyer should create new credentials under their own accounts and reconfigure the service. Existing Render accounts and personal provider accounts are not part of the source-code asset.

## Persistence and deployment

The service uses SQLite. Confirm the configured database path is on persistent storage in the target hosting environment. Ephemeral filesystems can lose the database when an instance restarts or is replaced.

The current public deployment references are:
- Frontend: https://market-radar-web.onrender.com
- Backend: https://market-radar-api-240q.onrender.com

These URLs are references to the existing deployment, not a promise of continued availability or a transfer of the hosting account.

## Operational limits and scaling work

- A single-process runner hosts multiple background workers; production scaling needs deliberate worker separation and shared persistence.
- SQLite is suitable for a compact single-instance deployment but is not a multi-instance coordination layer.
- Upstream RSS refresh cadence can dominate detection latency.
- Provider rate limits, anti-bot responses, feed schema changes, and exchange disconnects require ongoing monitoring.
- Add structured retry/backoff, provider-specific freshness SLAs, and replayable ingestion before positioning this as institutional infrastructure.
- Validate authentication, CORS policy, and write endpoints before exposing the API broadly.
