# Market Radar operations and recovery

## Production topology

- Frontend: Render web service `market-radar-web`.
- API and collectors: Render web service `market-radar-api`.
- Primary database: Neon PostgreSQL 17, Frankfurt region.
- Live event transport: server-sent events from `/api/stream`.
- Cross-asset quotes: Nasdaq/CNBC primary, Yahoo Finance fallback, and Gold-API for indicative XAU/USD spot. `GC=F` and `GLD` remain explicitly labelled futures/ETF proxies.
- Operational endpoints:
  - `/health` — process uptime, source freshness, degraded components, stream state, supervised worker state, Telegram delivery counters and in-process latency metrics.
  - `/api/sources` — source adapter health.
  - `/api/latency` — bounded in-process stage and source-lag percentiles.
  - `/api/market-state` — current in-memory market snapshot.

The API uses PostgreSQL when `DATABASE_URL` is present. SQLite is a local fallback and must not be used as the production database on Render's ephemeral filesystem.

## Retention

- SSE replay history: seven days, configurable with `STREAM_EVENT_RETENTION_DAYS`.
- Market quote snapshots: one validated sample per symbol/provider per minute, retained for 30 days by `MARKET_TICK_RETENTION_DAYS`.
- The API enforces both policies in its storage maintenance worker.
- The database also caps the stream table at `STREAM_EVENT_MAX_ROWS` (default 100,000).
- Story records, calendar events, source state and the append-only audit ledger are retained separately. The audit ledger is not subject to the stream or market-tick cleanup jobs.

## Backups and recovery

A manual Neon snapshot named `pre-production-hardening-2026-12-16` was created on 2026-12-16 before this hardening branch was prepared.

The current Neon project does not permit creating an automatic Neon snapshot schedule through its API. Its configured point-in-time history window is six hours. A GitHub Actions workflow (`.github/workflows/database-backup.yml`) has been added to create a daily PostgreSQL 17 custom-format dump, verify it with `pg_restore --list`, and store it as a private-repository artifact for seven days. It verifies the dump with `pg_restore --list`, restores it into an isolated PostgreSQL 17 container as a recovery smoke test, and stores the dump plus checksum as a private-repository artifact for 30 days. It requires the repository Actions secret `NEON_DIRECT_DATABASE_URL` containing the **direct**, non-pooled Neon connection string. The workflow cannot create a backup until that secret is configured. Do not treat a single manual snapshot or six-hour history as a full backup strategy.

Before a risky migration or data repair:

1. Create a named Neon snapshot of the production branch.
2. Record its ID and creation time in the change record.
3. Restore the snapshot to a separate branch, never directly over production.
4. Verify the restored branch is ready and compare row counts for `seen`, `calendar_events`, `stream_events`, and `telegram_outbox`.
5. Run the migration and application smoke checks against the restored branch.
6. Only after validation, plan a controlled database connection cutover. Keep the original production branch intact until the new branch has been verified.

If production data is damaged, restore to a new branch first. Do not finalize a restore over the live branch as an automatic recovery action.

## Schema migration policy

- Never edit a migration that has already been applied. Add a new numbered migration.
- The migration runner applies ordered PostgreSQL migrations and records each SHA-256 checksum in `market_radar.schema_migrations` (SQLite records its local migration in `schema_migrations`).
- Startup verifies the checksum and fails closed if an applied migration file has changed.
- CI must run migration checks against a disposable PostgreSQL service before merge.
- Keep migrations additive where possible. Destructive data changes require a snapshot and a separately reviewed rollback plan.

## Economic release values

The BLS employment, CPI, PPI and JOLTS workers read official BLS public time-series pages when the RSS/API endpoints are blocked. The latest values are attached to the matching BLS calendar event by reference month, not by the later time Market Radar happened to fetch them. Canadian CPI and other non-BLS events are excluded from BLS matching.

These values are labelled as latest/preliminary series observations. They may include revisions and are **not** a preserved first-release vintage or a market-consensus surprise. Forecast values remain blank when no trustworthy consensus source is available. The calendar should show the actual value, previous period, release source and data-vintage label rather than inventing a forecast.

## Independent validation

The scheduled GitHub Actions workflow `.github/workflows/market-data-validation.yml` runs daily and can also be dispatched manually. It compares Binance BTC/USDT against Yahoo BTC/USD, checks Nasdaq/CNBC primary quotes against Yahoo when the primary provider is available, compares XAU/USD spot with the separately labelled COMEX gold-futures proxy, and checks the freshness and coverage of BLS, BEA, FOMC and Census calendar sources. It stores a seven-day JSON report artifact.

A comparison is marked `single_provider` when Market Radar is already using Yahoo as its fallback; the workflow does not mislabel that as an independent pass. The gold spot/futures comparison is only a broad sanity check because the instruments have different bases. A failed comparison is a data-quality signal, not an automatic trading signal.

## Audit evidence

PostgreSQL migration `002_audit_events` creates a private append-only evidence ledger in `market_radar.audit_events`. SHA-256 hashes are calculated over canonical JSONB evidence. Database triggers capture:

- Story creation and classification/scoring updates, including score breakdown, model version, verification state, source attribution and processing timestamps.
- Economic-calendar event creation, updates and deletions.
- Source failures and recovery transitions (not every successful poll).
- Telegram outbox creation and delivery-state changes, including attempts and failure reasons.
- Minute-level market quote observations in `market_radar.market_ticks`, with source, venue, quote currency and provider timestamp.

Market quote snapshots are immutable within their minute bucket and retained for 30 days. Audit events are append-only; UPDATE and DELETE are blocked by a database trigger. The audit ledger is currently retained indefinitely. These records support traceability, not a claim that every upstream report has been independently verified.

## Security controls

- Keep `DATABASE_URL`, `TELEGRAM_BOT_TOKEN`, `INGEST_BEARER_TOKEN`, and any read token in Render's secret environment variables only.
- Never put secrets in `NEXT_PUBLIC_*` variables, URLs, logs, issue comments, or browser storage.
- Push ingestion requires `Authorization: Bearer ...` and a configured `INGEST_BEARER_TOKEN`.
- If `MARKET_RADAR_READ_TOKEN` is configured, read API access requires the Authorization header. Query-string tokens are rejected to avoid leakage through logs and browser history.
- CORS is an origin policy, not authentication. Keep the production allowlist explicit.
- Review dependency audit results and all new public endpoints before deployment.

## Production load testing

The `Market Radar Production Load Test` GitHub Actions workflow is manually triggered and performs GET-only requests against `/health`, `/api/news`, `/api/calendar`, `/api/market-state`, `/api/sources` and `/api/latency`. Defaults are five concurrent clients, one request per second in aggregate, and five minutes. It records per-endpoint p50/p95/p99 latency, maximum latency, response bytes, HTTP statuses and failures in a 30-day artifact.

The run fails when the overall error rate exceeds 2%, p95 exceeds 6 seconds or p99 exceeds 20 seconds. Keep the default load on the free Render instance; increase duration only for planned validation windows, and do not run stress-level concurrency during major market releases.

## Monitoring and incident response

1. Check `/health` first. A process can be up while individual sources are degraded.
2. Check `/api/sources` for the adapter with the failing state and its last successful fetch.
3. Check the `workers` object in `/health` for stopped or degraded background tasks, restart counts and the last exception type. Workers restart with bounded exponential backoff.
4. Check `telegram_delivery` in `/health` for sent, rejected, ambiguous and filtered counts. These counters are process-local; the PostgreSQL `telegram_outbox` rows remain the durable delivery record.
5. Check `/api/latency` for server-side stage latency and publication-to-detection lag. These measurements are process-local and reset on restart.
6. Inspect Render application and request logs for exceptions, 5xx responses, restarts and deployment events.
7. Check the Telegram outbox states (`pending`, `sending`, `sent`, `unknown`, `filtered`, `expired`) before retrying a notification. An `unknown` result is deliberately quarantined to avoid duplicate delivery.
6. If the database is unavailable, avoid manual writes or destructive cleanup. Let the retry queue recover, then reconcile source and delivery state.

Current limitations: Render health-check paths are not configured on the services; automatic Neon snapshot scheduling is unavailable on the current project; API latency samples and worker counters are process-local; the independent validation workflow for cross-provider price deviations is not yet deployed; and there is not yet an independent alert for monitoring failures. Yahoo and Gold-API quotes are timestamped fallbacks, not guaranteed exchange-grade execution feeds. These remain production-hardening work, not completed controls.
