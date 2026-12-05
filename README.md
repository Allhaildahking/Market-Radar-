# Market Radar

**A source-attributed financial intelligence terminal for monitoring market-moving news, macro releases, crypto market activity, and data-source health.**

Market Radar combines a Next.js terminal interface with an asynchronous Python ingestion service. It is designed to help users monitor information from public publisher feeds, official releases, and exchange data without presenting unverified figures as facts.

> **Product status:** Active development. This is a working software asset, not a production-grade institutional newswire. Feed freshness, provider availability, exchange coverage, and deployment uptime depend on external services and hosting.

## Product

- Live news stream delivered to the browser through Server-Sent Events (SSE).
- Story grouping, impact scoring, category filters, search, and source-attributed detail views.
- Publisher-feed ingestion with persistence and deduplication.
- Source-health reporting for configured feeds and discovery bridges.
- Economic calendar data with local-time display.
- Public crypto ticker stream and liquidation monitoring.
- Separate data modules for releases, liquidations, Bitcoin halving, and U.S. debt tracking.
- Responsive desktop and mobile terminal interface.
- Explicit source and coverage caveats where the underlying data is incomplete.

## Architecture

```text
Public publisher feeds / official sources / exchange streams
                         |
                         v
          Python async ingestion service
       normalize -> classify -> deduplicate
                         |
                 SQLite event store
                         |
              API + Server-Sent Events
                         |
                         v
              Next.js terminal UI
```

The backend also runs source-specific workers for RSS collection, X-feed bridges, GDELT discovery, official-page scraping, economic-calendar updates, crypto liquidations, and market tickers. Each external source can fail or be rate-limited independently.

## Technology

- Frontend: Next.js 15, React 19, TypeScript
- Backend: Python, aiohttp, asyncio
- Persistence: SQLite
- Delivery: HTTP API and Server-Sent Events
- Data inputs: RSS/Atom feeds, public exchange streams, calendar/release sources, and configured public-source bridges

## Local development

### Backend

Python 3.11+ is required.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python -m market_radar
```

The backend exposes its API on the configured host and port. Check the configured health endpoint before connecting the frontend.

### Frontend

Node.js 20+ is recommended.

```bash
npm install
npm run dev
```

The frontend reads its backend URL from the application configuration in `app/page.tsx`. For local development, point it at the local backend.

Never commit API keys, bot tokens, or other credentials. Use environment variables for all secrets.

## Data and operational limitations

- RSS polling speed is not the same as publisher publication speed.
- An SSE connection measures delivery from the backend to the browser; it does not prove end-to-end source latency.
- X ingestion depends on configured, permitted RSS bridges and is not a direct authenticated X API integration.
- GDELT and publisher endpoints may rate-limit, block, or change their responses.
- Crypto liquidation feeds are exchange-specific snapshots/streams, not a complete market-wide total.
- Economic-calendar entries and official release actuals are only as complete and fresh as their upstream sources.
- Custom-feed creation is currently local UI state; query execution and durable custom-feed persistence are not implemented.
- A visible connection indicator does not mean every upstream source is healthy.

## Acquisition information

The repository includes a buyer-oriented technical and product package:

- [Acquisition overview](docs/acquisition/OVERVIEW.md)
- [Feature inventory](docs/acquisition/FEATURES.md)
- [Technical architecture](docs/acquisition/TECHNICAL.md)
- [Demo and screenshot status](docs/acquisition/DEMO.md)
- [Buyer due-diligence checklist](docs/acquisition/BUYER_DUE_DILIGENCE.md)

## Ownership and third-party rights

The repository does not currently include a project-level open-source licence. No broad reuse or redistribution rights should be assumed from public repository visibility. An acquisition would require a separate written intellectual-property assignment and a review of third-party dependencies, provider terms, data rights, trademarks, and any bundled assets. The seller can transfer only rights they actually own.

## Safety

Market Radar is an information-monitoring product, not a trading adviser or execution system. Headlines and impact labels are informational and should not be treated as instructions to buy or sell financial instruments.
