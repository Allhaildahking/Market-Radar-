CREATE SCHEMA IF NOT EXISTS market_radar;
-- Market Radar intelligence foundation v1.1 (PostgreSQL)
-- Applied inside the private market_radar schema; never expose via Supabase Data API.
CREATE TABLE IF NOT EXISTS market_radar.dossiers (
  dossier_id TEXT PRIMARY KEY,
  cluster_key TEXT NOT NULL,
  category TEXT NOT NULL,
  impact_tier TEXT NOT NULL CHECK (impact_tier IN ('HIGH','MODERATE','INFO')),
  editorial_status TEXT NOT NULL CHECK (editorial_status IN ('CURRENT','UPDATED','CORRECTED','WALKED_BACK')),
  current_editorial_revision INTEGER NOT NULL DEFAULT 1 CHECK (current_editorial_revision > 0),
  resource_version BIGINT NOT NULL DEFAULT 1 CHECK (resource_version > 0),
  source_published_at TIMESTAMPTZ,
  ingested_at TIMESTAMPTZ NOT NULL,
  last_updated_at TIMESTAMPTZ NOT NULL,
  payload_json JSONB NOT NULL CHECK (jsonb_typeof(payload_json) = 'object')
);
CREATE INDEX IF NOT EXISTS idx_dossiers_ingested ON market_radar.dossiers(ingested_at DESC);
CREATE INDEX IF NOT EXISTS idx_dossiers_cluster ON market_radar.dossiers(cluster_key);

CREATE TABLE IF NOT EXISTS market_radar.dossier_revisions (
  revision_id TEXT PRIMARY KEY,
  dossier_id TEXT NOT NULL REFERENCES market_radar.dossiers(dossier_id),
  rev_number INTEGER NOT NULL CHECK (rev_number > 0),
  change_type TEXT NOT NULL CHECK (change_type IN ('INITIAL','SUBSTANTIVE_UPDATE','CORRECTION','WALK_BACK')),
  headline TEXT NOT NULL,
  subdeck TEXT,
  diff_summary TEXT,
  source_url TEXT,
  content_hash TEXT NOT NULL,
  raw_snapshot_ref TEXT NOT NULL,
  recorded_at TIMESTAMPTZ NOT NULL,
  UNIQUE(dossier_id, rev_number)
);
CREATE INDEX IF NOT EXISTS idx_dossier_revisions_order ON market_radar.dossier_revisions(dossier_id, rev_number);

CREATE TABLE IF NOT EXISTS market_radar.dossier_source_snapshots (
  snapshot_id TEXT PRIMARY KEY,
  dossier_id TEXT NOT NULL REFERENCES market_radar.dossiers(dossier_id),
  revision_id TEXT REFERENCES market_radar.dossier_revisions(revision_id),
  source_id TEXT NOT NULL,
  source_name TEXT NOT NULL,
  source_type TEXT NOT NULL,
  source_url TEXT NOT NULL,
  snapshot_uri TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  source_published_at TIMESTAMPTZ,
  ingested_at TIMESTAMPTZ NOT NULL,
  rights_note TEXT,
  UNIQUE(dossier_id, source_id, content_hash)
);
CREATE INDEX IF NOT EXISTS idx_dossier_snapshots_dossier ON market_radar.dossier_source_snapshots(dossier_id, ingested_at DESC);

CREATE TABLE IF NOT EXISTS market_radar.market_ticks (
  symbol TEXT NOT NULL,
  venue TEXT NOT NULL,
  source TEXT NOT NULL,
  quote_currency TEXT NOT NULL,
  event_ts_ms BIGINT NOT NULL,
  ingested_at_ms BIGINT NOT NULL,
  price_basis TEXT NOT NULL CHECK (price_basis IN ('MID','LAST_TRADE','BID','ASK','INDEX')),
  bid DOUBLE PRECISION,
  ask DOUBLE PRECISION,
  mid DOUBLE PRECISION NOT NULL CHECK (mid > 0),
  PRIMARY KEY(symbol, venue, source, quote_currency, event_ts_ms, price_basis)
);
CREATE INDEX IF NOT EXISTS idx_market_ticks_lookup ON market_radar.market_ticks(symbol, venue, quote_currency, event_ts_ms);

CREATE TABLE IF NOT EXISTS market_radar.reaction_windows (
  dossier_id TEXT NOT NULL REFERENCES market_radar.dossiers(dossier_id),
  symbol TEXT NOT NULL,
  venue TEXT NOT NULL,
  source TEXT NOT NULL,
  quote_currency TEXT NOT NULL,
  window_label TEXT NOT NULL CHECK (window_label IN ('T+1m','T+5m','T+15m','T+1h','T+4h','T+24h')),
  target_ts_ms BIGINT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('PENDING','RECORDED','MISSING')),
  observed_ts_ms BIGINT,
  observed_price DOUBLE PRECISION,
  delta_pct DOUBLE PRECISION,
  delta_bps DOUBLE PRECISION,
  evaluated_at TIMESTAMPTZ,
  missing_reason TEXT CHECK (missing_reason IS NULL OR missing_reason IN ('NO_TICK_IN_TOLERANCE','VENUE_DISCONNECTED','MARKET_CLOSED','SOURCE_UNAVAILABLE','INVALID_PRICE')),
  PRIMARY KEY(dossier_id, symbol, venue, source, quote_currency, window_label),
  CHECK ((status = 'PENDING' AND evaluated_at IS NULL AND missing_reason IS NULL)
      OR (status = 'RECORDED' AND observed_ts_ms IS NOT NULL AND observed_price IS NOT NULL AND evaluated_at IS NOT NULL AND missing_reason IS NULL)
      OR (status = 'MISSING' AND evaluated_at IS NOT NULL AND missing_reason IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_reaction_pending ON market_radar.reaction_windows(status, target_ts_ms) WHERE status = 'PENDING';

CREATE TABLE IF NOT EXISTS market_radar.user_dossier_state (
  user_id TEXT NOT NULL,
  dossier_id TEXT NOT NULL REFERENCES market_radar.dossiers(dossier_id),
  bookmarked BOOLEAN NOT NULL DEFAULT FALSE,
  read_at TIMESTAMPTZ,
  custom_tags_json JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(custom_tags_json) = 'array'),
  PRIMARY KEY(user_id, dossier_id)
);
CREATE TABLE IF NOT EXISTS market_radar.thesis_notes (
  note_id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL,
  dossier_id TEXT NOT NULL REFERENCES market_radar.dossiers(dossier_id),
  created_at TIMESTAMPTZ NOT NULL,
  payload_json JSONB NOT NULL CHECK (jsonb_typeof(payload_json) = 'object')
);
CREATE INDEX IF NOT EXISTS idx_thesis_user_dossier ON market_radar.thesis_notes(user_id, dossier_id, created_at DESC);

CREATE OR REPLACE FUNCTION market_radar.reject_dossier_revision_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'dossier_revisions is append-only';
END;
$$;
DROP TRIGGER IF EXISTS trg_dossier_revisions_immutable ON market_radar.dossier_revisions;
CREATE TRIGGER trg_dossier_revisions_immutable
BEFORE UPDATE OR DELETE ON market_radar.dossier_revisions
FOR EACH ROW EXECUTE FUNCTION market_radar.reject_dossier_revision_mutation();

CREATE OR REPLACE FUNCTION market_radar.reject_source_snapshot_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'dossier_source_snapshots is append-only';
END;
$$;
DROP TRIGGER IF EXISTS trg_dossier_source_snapshots_immutable ON market_radar.dossier_source_snapshots;
CREATE TRIGGER trg_dossier_source_snapshots_immutable
BEFORE UPDATE OR DELETE ON market_radar.dossier_source_snapshots
FOR EACH ROW EXECUTE FUNCTION market_radar.reject_source_snapshot_mutation();
