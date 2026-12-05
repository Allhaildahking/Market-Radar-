# Market Radar — Acquisition Overview

## Asset summary

Market Radar is a source-attributed financial intelligence terminal combining a browser-based news workspace with a Python ingestion and market-data service.

**Repository:** https://github.com/Allhaildahking/Market-Radar-

**Current public demo URLs:**
- Frontend: https://market-radar-web.onrender.com
- Backend: https://market-radar-api-240q.onrender.com

**Current sale status:** Acquisition candidate; not yet buyer-ready for transfer. This document describes the source code reviewed on 5 December 2026. It is not a warranty of uptime, completeness, performance, revenue, or regulatory compliance.

## What a buyer acquires

Subject to verification of ownership and third-party rights, the intended asset includes:
- The Next.js frontend source code and UI components.
- The Python ingestion, classification, source adapters, API, and persistence code.
- Existing tests, configuration examples, deployment files, and technical documentation.
- The project name and original project-specific design/code only to the extent those rights are owned and transferable by the seller.
- A handover of repository access and deployment configuration by separate agreement.

The buyer does **not** automatically acquire:
- Third-party APIs, data feeds, exchange services, hosting accounts, or vendor accounts.
- Rights to republish third-party news content or bypass provider restrictions.
- Any external trademarks, logos, datasets, or other third-party assets.
- A guarantee that free hosting or external providers will remain available.

## Product proposition

The product's strongest commercial angle is a compact, configurable market-monitoring terminal for independent traders, research desks, crypto-focused publishers, or small financial communities that need source-attributed headlines and selected market context in one interface.

The strongest differentiators visible in the code are:
1. A single terminal UI connected to a persistent backend event store.
2. SSE delivery for new stories and market events.
3. Source-health visibility rather than a misleading all-green connection badge.
4. News detail views with attribution, related coverage, verification metadata, and source links.
5. A combination of publisher feeds, official-source monitoring, economic-calendar data, crypto tickers, and liquidation monitoring.

This is a product hypothesis, not evidence of paying customers or validated demand.

## Current condition

- Frontend and backend code both exist.
- The backend contains separate workers for feeds, X RSS bridges, GDELT discovery, public-source scraping, calendar data, liquidation data, and market tickers.
- The frontend consumes REST endpoints and an SSE stream.
- The project has automated tests and a GitHub Actions CI workflow.
- The live demo could not be independently captured during this audit: the hosting URL returned a 503 to a content fetch, and a browser session was blocked by an anti-bot/protection check. A buyer should receive a working demo link and fresh screenshots only after this is resolved.
- No project-level licence file is present in the repository. Public visibility is not a licence.

## Recommended transaction structure

For an outright sale, use a written asset/IP assignment that identifies:
- The exact repository and commit SHA being transferred.
- The source files, original assets, domain names, and deployment assets included.
- Excluded third-party software, trademarks, APIs, data, and accounts.
- The buyer's responsibility for new hosting and provider accounts.
- Whether any handover assistance is included, and its duration.
- The payment, transfer, acceptance, and post-transfer support terms.

Do not transfer API credentials or personal accounts as part of the source-code handover. The buyer should create their own provider credentials.
