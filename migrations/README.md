# Market Radar intelligence foundation v1.1

This migration introduces the shared Dossier domain, immutable editorial revision
history, per-source snapshot metadata, venue-aware market ticks, auditable reaction
windows, and separate user-owned state.

## Apply

The migration is intentionally explicit and is not run automatically by legacy
store constructors.

- PostgreSQL production: use a psycopg 3 connection to the application's private
  `market_radar` schema and call
  `apply_postgres_intelligence_migration(connection)` from
  `market_radar.intelligence_migrations`.
- SQLite development/tests: call
  `apply_sqlite_intelligence_migration(connection)` from the same module.

Both migrations are idempotent. PostgreSQL objects are schema-qualified. SQLite
requires JSON1 and foreign-key enforcement.

## Storage rules

- `dossier_revisions` is append-only and protected by database triggers.
- `dossiers.resource_version` is independent of
  `dossiers.current_editorial_revision`.
- Market tick identity includes symbol, venue, source, quote currency, event
  timestamp and price basis. Ingestion timestamp is retained separately.
- Reaction windows record `PENDING`, `RECORDED`, or `MISSING`; missing windows
  require an evaluation timestamp and reason.
- User-owned tables are separate from shared Dossier payloads. Application
  endpoints must derive the user key from verified server-side authentication
  context and include that key in every read/update/delete predicate. Do not accept
  user IDs from request bodies or query parameters.
- Raw source bytes belong in immutable object storage. The local adapter is for
  development/tests only and refuses production mode. Configure provider-level
  versioning/retention or object lock for durable production storage.

## Licensing

A source's `rights_note` and `source_type` are metadata, not a legal conclusion.
Before exposing historical ticks, replay exports or webhooks commercially, review
the applicable venue/provider display, retention and redistribution terms.
