# Market Radar operations and recovery

## Production topology

- Frontend: Render web service `market-radar-web`.
- API and collectors: Render web service `market-radar-api`.
- Primary database: Neon PostgreSQL 17, Frankfurt region.
- Live event transport: server-sent events from `/api/stream`.
- Operational endpoints:
  - `/health` — process uptime, source freshness, degraded components, stream state, supervised worker state, Telegram delivery counters and in-process latency metrics.
  - `/api/sources` — source adapter health.
  - `/api/latency` — bounded in-process stage and source-lag percentiles.
  - `/api/market-state` — current in-memory market snapshot.

The API uses PostgreSQL when `DATABASE_URL` is present. SQLite is a local fallback and must not be used as the production database on Render's ephemeral filesystem.

## Retention

- SSE replay history: seven days, configurable with `STREAM_EVENT_RETENTION_DAYS`.
- The API enforces retention at startup and the storage maintenance worker repeats cleanup on a timer.
- The database also caps the stream table at `STREAM_EVENT_MAX_ROWS` (default 100,000).
- News records, calendar events, source state and Telegram delivery records are not deleted by the SSE retention job. They need separate reviewed retention policies because they are also used for deduplication, replay, and audit evidence.

## Backups and recovery

A manual Neon snapshot named `pre-production-hardening-2026-12-16` was created on 2026-12-16 before this hardening branch was prepared.

The current Neon project does not permit creating an automatic Neon snapshot schedule through its API. Its configured point-in-time history window is six hours. A GitHub Actions workflow (`.github/workflows/database-backup.yml`) has been added to create a daily PostgreSQL 17 custom-format dump, verify it with `pg_restore --list`, and store it as a private-repository artifact for seven days. It requires the repository Actions secret `NEON_DIRECT_DATABASE_URL` containing the **direct**, non-pooled Neon connection string. The workflow cannot create a backup until that secret is configured. Do not treat a single manual snapshot or six-hour history as a full backup strategy.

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
- The intelligence migration runner records the SHA-256 checksum in `market_radar.schema_migrations` (PostgreSQL) or `schema_migrations` (SQLite).
- Startup verifies the checksum and fails closed if an applied migration file has changed.
- CI must run migration checks against a disposable PostgreSQL service before merge.
- Keep migrations additive where possible. Destructive data changes require a snapshot and a separately reviewed rollback plan.

## Security controls

- Keep `DATABASE_URL`, `TELEGRAM_BOT_TOKEN`, `INGEST_BEARER_TOKEN`, and any read token in Render's secret environment variables only.
- Never put secrets in `NEXT_PUBLIC_*` variables, URLs, logs, issue comments, or browser storage.
- Push ingestion requires `Authorization: Bearer ...` and a configured `INGEST_BEARER_TOKEN`.
- If `MARKET_RADAR_READ_TOKEN` is configured, read API access requires the Authorization header. Query-string tokens are rejected to avoid leakage through logs and browser history.
- CORS is an origin policy, not authentication. Keep the production allowlist explicit.
- Review dependency audit results and all new public endpoints before deployment.

## Monitoring and incident response

1. Check `/health` first. A process can be up while individual sources are degraded.
2. Check `/api/sources` for the adapter with the failing state and its last successful fetch.
3. Check the `workers` object in `/health` for stopped or degraded background tasks, restart counts and the last exception type. Workers restart with bounded exponential backoff.
4. Check `telegram_delivery` in `/health` for sent, rejected, ambiguous and filtered counts. These counters are process-local; the PostgreSQL `telegram_outbox` rows remain the durable delivery record.
5. Check `/api/latency` for server-side stage latency and publication-to-detection lag. These measurements are process-local and reset on restart.
6. Inspect Render application and request logs for exceptions, 5xx responses, restarts and deployment events.
7. Check the Telegram outbox states (`pending`, `sending`, `sent`, `unknown`, `filtered`, `expired`) before retrying a notification. An `unknown` result is deliberately quarantined to avoid duplicate delivery.
6. If the database is unavailable, avoid manual writes or destructive cleanup. Let the retry queue recover, then reconcile source and delivery state.

Current limitations: Render health-check paths are not configured on the services; automatic Neon snapshot scheduling is unavailable on the current project; API latency samples and worker counters are process-local; and there is not yet an independent alert for monitoring failures. These remain production-hardening work, not completed controls.
