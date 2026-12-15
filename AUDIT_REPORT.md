# Market Radar — Engineering & Product Audit

**Audit date:** 15 December 2026
**Branch:** audit/institutional-terminal-overhaul  
**Scope:** frontend, API, ingestion, storage, streaming, market data, calendar, story intelligence, configuration, tests and project documentation.

## Executive assessment

Market Radar has a useful foundation: source-first ingestion, a canonical event contract, timestamp separation, SQLite write serialization, SSE replay, official calendar adapters, explicit source attribution and conservative story analysis.

It is **not yet an institutional-grade terminal**. The largest gaps are infrastructure and data coverage, not color or typography: the current deployment uses a free host with ephemeral storage, collectors and API share one process, upstream sources are public and uneven, and there is no licensed real-time newswire or production service-level commitment.

This audit improves reliability and user-facing honesty without pretending those structural limits have disappeared.

## Changes in this audit

### Frontend and interaction

- Increased readability and contrast across story headlines, summaries, metadata, calendar rows and controls.
- Reworked the base palette toward neutral graphite/slate with green reserved for positive/live states and amber for warnings.
- Removed the runtime Google Fonts dependency.
- Replaced text-character navigation marks with consistent Lucide icons.
- Added Cmd/Ctrl+K search focus and Escape handling for the custom-feed dialog.
- Removed a non-functional scope control, unreachable new-items banner and inert profile button.
- Wired the original-source action.
- Corrected the empty-feed message so it no longer claims that displayed stories are verified.
- Added dialog semantics to the feed and navigation drawers.
- Made the feed footer distinguish a live stream from a reconnecting stream.
- Replaced vague source availability labels with responding-source counts.
- Made quote age advance continuously without forcing a full-page render every second. Timestamp-less XAUUSD quotes are unverified, not live.
- Unified the home and calendar views on the same BiQuote XAUUSD reference and explicit Binance/BiQuote source labels.
- Added quote-age labels to the dedicated liquidation market-watch view.
- Displayed X bridge and GDELT discovery states, including disabled, rate-limited and stale states, rather than implying they are active.

### Backend and data integrity

- The initial market-state snapshot now queries persisted event types independently. High-frequency ticker updates can no longer crowd the latest liquidation summary out of the snapshot.
- The market-state endpoint restores recent liquidation records, the latest summary and ticker snapshots from the event store when that SQLite file is available.
- Added periodic liquidation summaries and explicit connected/reconnecting state for Binance and Bybit streams. A quiet market no longer leaves an old summary labelled LIVE.
- Restored the rolling 30-minute liquidation window from recent persisted liquidation events at process startup.
- Hardened liquidation payload handling against non-finite values and out-of-order events.
- Added stable-connection-aware reconnect backoff to the Binance spot ticker stream.
- News enrichment now runs only on the records returned to the browser, rather than on the entire 2,000-record working set on every request.
- Source URLs from feeds and push ingestion must be valid HTTP(S) links with a hostname; credentials in ingested URLs are rejected.
- Corrupt stream payloads are skipped by history readers instead of taking down an API snapshot.
- The collector uses the configured, transparent User-Agent instead of impersonating a desktop browser.
- Updated the Federal Reserve feed to HTTPS.
- Corrected the sample CORS allowlist and polling interval so they match backend enforcement.

### Documentation and tests

- Replaced the outdated Telegram-starter README with an accurate description of the current terminal, architecture, endpoints and limitations.
- Updated the terminal README to describe persisted SSE event envelopes and the ephemeral-filesystem caveat.
- Added tests for persisted market-state recovery, event-type-scoped storage queries, liquidation status and rolling-window restoration, ticker reconnect backoff, malformed source URLs, corrupt stream rows and related ingestion behavior.

## Remaining blockers before an institutional-grade claim

### P0 — Durable shared storage

The current deployment uses SQLite on a Render Free ephemeral filesystem. A redeploy or instance replacement can erase news, calendar and stream history. The new recovery logic helps only while the SQLite file itself survives.

**Required:** move the canonical store to managed PostgreSQL or a properly mounted persistent disk, add backups, migration/restore tests and a documented retention policy.

### P0 — Separate ingestion from the read API

Collectors, WebSockets, market streams and HTTP/SSE currently run in one process. A process restart affects both ingestion and browser delivery.

**Required:** after shared storage is in place, move collectors into a dedicated worker service. Keep the API focused on reading persisted state and serving SSE. Do not split the processes while they still have isolated local SQLite files.

### P0 — Licensed and measurable data coverage

Public RSS feeds, public exchange streams, GDELT discovery and optional X bridges do not provide complete institutional coverage. Publishers can delay, block, change or omit feed entries. Binance and Bybit liquidation data is not a market-wide total.

**Required:** document source entitlements and coverage, add redundant providers for critical feeds, measure source-to-detection latency over a meaningful sample, and show per-source freshness and degradation. Do not market the system as a real-time newswire.

### P1 — Retention and database operations

The stream-event table is bounded, but the main seen-story table has no explicit retention/archival policy. Calendar history also needs a defined lifecycle. SQLite growth, backups, compaction and recovery are not yet operated as a production data service.

**Required:** define hot and archive retention, database size alerts, scheduled backups, restore drills and cleanup/compaction behavior.

### P1 — Reproducible builds

The frontend has no committed npm lockfile and dependencies use version ranges. Python requirements also use ranges rather than a fully resolved lock. CI uses npm install, not npm ci.

**Required:** commit lockfiles, pin the runtime versions, use deterministic installs and add dependency/security scanning.

### P1 — Maintainability

The main terminal page and module page are large client components. The stylesheet has accumulated layers of overrides, and API payloads rely heavily on any.

**Required:** split the UI into typed components, define shared API response types, centralize design tokens, consolidate CSS and add formatting/lint checks. Do this in small reviewed changes to avoid destabilizing the working terminal.

### P1 — API access model

Read endpoints are public by default. The optional read-token middleware currently accepts a token in the query string, which can leak through URL logs, while the browser's native EventSource does not send a custom Authorization header. Do not enable a read token for the browser terminal until the project adopts a proper cookie/session or short-lived stream-ticket design. Push ingestion remains protected by its bearer token. CORS is not authentication.

### P1 — Production validation and observability

Current CI runs Python tests, TypeScript checks and a Next.js production build. It does not yet provide browser end-to-end tests, visual regression, load tests, provider contract tests, failure-injection tests, external alerting or a production uptime/latency SLO.

**Required:** add browser tests for core workflows, screenshot checks at desktop/tablet/mobile widths, reconnect/replay tests under load, provider contract tests, external health monitoring and incident alerts.

## Recommended order

1. Move SQLite state to a shared persistent database and prove backup/restore.
2. Separate ingestion workers from the API using that shared store.
3. Add retention, monitoring, source-level freshness and provider redundancy.
4. Add browser, visual, load and failure-recovery tests.
5. Refactor the large frontend components and consolidate the design system without moving established controls unnecessarily.

## Release gate

The UI should be described as an **institutional-style market-monitoring terminal**, not an institutional-grade data service, until durable storage, independent worker operation, licensed/redundant coverage, recovery testing and measurable service objectives are in place.


## 15 December 2026 — production reliability follow-up

### Verified in the live service before changes

- Render API service `market-radar-api` is on the Free plan in Frankfurt and deploys automatically from `main`.
- `/health` was responding, but reported a degraded BLS primary release path.
- Official BLS public time-series pages successfully returned the November 2026 employment series (NFP change, unemployment and average hourly earnings); the RSS release feeds returned HTTP 403. FRED was in standby after BLS fallback success.
- GDELT primary discovery was in cooldown and the service was using Google News RSS fallback. Earlier logs showed HTTP 429 from the Google News fallback.
- Bluesky public AppView search was connected. The API's old `x` compatibility field incorrectly pointed at Bluesky; X itself was not connected.
- Binance and Bybit liquidation streams were reported as connected; the current 30-minute window contained no observed liquidation events.
- The official economic calendar and live-release pages were populated. The calendar contained 177 scheduled events at the time of the check.

### Changes in the reliability branch

- BLS principal-indicator snapshots now use a value-derived deduplication key, so repeated polling does not collide on a constant report URL and new revised values can be persisted. They are marked as silent bootstrap snapshots, not breaking news.
- GDELT now applies independent `Retry-After` cooldowns to Google News, Yahoo Finance and publisher RSS fallbacks, preventing repeated 429 requests on every search cycle.
- The API explicitly reports X as disabled and Bluesky separately; the terminal labels the actual social provider correctly.
- Added free public cross-asset quote polling for UUP as a USD ETF proxy, the US 10-year yield, SPY, QQQ and GLD as a gold ETF proxy, alongside Binance crypto and the existing BiQuote XAUUSD reference. Quote timestamps, freshness and provider attribution are retained.
- Added 5m, 15m and 60m observed price-reaction windows around releases with verified publication timestamps and usable before/after quotes. Results are labelled as observed movement, not causal attribution.
- Added numeric conflict checks for matching indicator/reference-period release data. Disagreements retain both source attributions and are exposed in the release detail view instead of silently replacing the official value.
- Added tests for the above paths and constrained Next.js build workers to one CPU so production builds work in low-resource environments. CI now uses `npm ci` with the committed lockfile.

### Remaining hard limits / not enabled

- Consensus forecasts remain unavailable because official schedules do not publish market consensus and no reliable zero-cost consensus provider is configured. Forecast fields remain null rather than fabricated.
- AI rewriting is not enabled because no AI provider key is configured. Original publisher wording and source attribution remain authoritative.
- Cross-asset prices use public Nasdaq ETF quotes (UUP, GLD, SPY, QQQ) and CNBC US10Y quotes; UUP and GLD are proxies, not DXY or spot-gold indices. These are public indicative quotes, not execution prices. Market-reaction windows require a verified release timestamp and quotes from both sides of the event.
- The Render service still has no configured health-check path in its service settings. The settings-update operation is not available through the connected Render controls; this remains a dashboard configuration item.
- The Render web service is Free. The Supabase project named `Market Radar` is `ACTIVE_HEALTHY`, and its organization subscription is `free`; the Render service has a `DATABASE_URL` variable configured. The exact connection target cannot be confirmed from the secret value, but the Supabase project and Render configuration support the $0 deployment goal. Recheck the Supabase usage/billing dashboard for quota overages.
- The current production service has not yet received this branch. Production behaviour for the new BLS persistence, fallback cooldowns, cross-asset polling, market-reaction windows and conflict UI must be verified after CI passes and the branch is deployed.
