# Market Radar database operations

## Durability policy

- PostgreSQL remains the durable store. The process keeps bounded in-memory read caches for the dashboard and collectors.
- Routine feed and calendar writes may be coalesced while the store is in idle mode. The flush interval is controlled by `POSTGRES_FLUSH_INTERVAL_SECONDS`, defaulting to 300 seconds (minimum 60 seconds).
- Telegram outbox transitions, market-tick snapshots, high/critical stories, score/classification/verification changes, official release actuals, source failure/recovery transitions and calendar deletions are written immediately rather than waiting for the batch.
- If PostgreSQL is unavailable, queued routine writes remain pending for the next maintenance flush. Critical writes are attempted immediately and failures are logged. A process restart during a database outage can still lose unflushed routine writes; keep the database healthy and monitor storage-maintenance errors.

## Retention

- SSE stream events: seven days by default, controlled by `STREAM_EVENT_RETENTION_DAYS`.
- Market tick snapshots: 30 days by default, controlled by `MARKET_TICK_RETENTION_DAYS`.
- Audit evidence: append-only; do not apply the market-tick or stream retention jobs to `market_radar.audit_events`.

## Audit evidence

- `market_radar.audit_events` records story insert/update evidence (scores, assets, reasons, scoring model, verification, timestamps and related coverage), calendar event changes, source failure/recovery transitions and Telegram delivery state changes.
- Each evidence row carries a SHA-256 evidence hash. The database triggers reject update/delete/truncate operations on the audit ledger.
- `market_radar.market_ticks` stores minute-bucketed immutable quote snapshots with source, instrument, price basis and timestamp.

## Backups and restore

- The GitHub Actions backup workflow runs daily and stores a custom-format PostgreSQL dump as a private-repository artifact with 30-day retention.
- Configure the repository Actions secret `NEON_DIRECT_DATABASE_URL` with the Neon direct connection string. Do not put this value in source files, logs or browser-exposed variables.
- CI performs a real dump/restore smoke test against a disposable PostgreSQL instance.
- For recovery, restore the artifact into a new Neon branch/database first, verify migrations, row counts and the API, then plan a controlled connection-string switch. Do not restore over production blindly.

## Migration checks

- Migrations are versioned and applied at startup before workers begin.
- CI applies the migration set to a clean PostgreSQL service and verifies the audit tables, triggers, market-tick table and backup/restore path.
- On a migration failure, stop deployment, inspect the failing SQL and database migration ledger, correct forward with a new migration, and redeploy. Do not manually edit the migration ledger to bypass a failed migration.
