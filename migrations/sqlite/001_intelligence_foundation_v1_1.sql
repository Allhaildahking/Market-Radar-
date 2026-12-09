-- Market Radar intelligence foundation v1.1 (SQLite)
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS dossiers (
  dossier_id TEXT PRIMARY KEY, cluster_key TEXT NOT NULL, category TEXT NOT NULL,
  impact_tier TEXT NOT NULL CHECK (impact_tier IN ('HIGH','MODERATE','INFO')),
  editorial_status TEXT NOT NULL CHECK (editorial_status IN ('CURRENT','UPDATED','CORRECTED','WALKED_BACK')),
  current_editorial_revision INTEGER NOT NULL DEFAULT 1 CHECK (current_editorial_revision > 0),
  resource_version INTEGER NOT NULL DEFAULT 1 CHECK (resource_version > 0),
  source_published_at TEXT, ingested_at TEXT NOT NULL, last_updated_at TEXT NOT NULL,
  payload_json TEXT NOT NULL CHECK (json_valid(payload_json) AND json_type(payload_json) = 'object')
);
CREATE INDEX IF NOT EXISTS idx_dossiers_ingested ON dossiers(ingested_at DESC);
CREATE INDEX IF NOT EXISTS idx_dossiers_cluster ON dossiers(cluster_key);

CREATE TABLE IF NOT EXISTS dossier_revisions (
  revision_id TEXT PRIMARY KEY, dossier_id TEXT NOT NULL REFERENCES dossiers(dossier_id),
  rev_number INTEGER NOT NULL CHECK (rev_number > 0),
  change_type TEXT NOT NULL CHECK (change_type IN ('INITIAL','SUBSTANTIVE_UPDATE','CORRECTION','WALK_BACK')),
  headline TEXT NOT NULL, subdeck TEXT, diff_summary TEXT, source_url TEXT,
  content_hash TEXT NOT NULL, raw_snapshot_ref TEXT NOT NULL, recorded_at TEXT NOT NULL,
  UNIQUE(dossier_id, rev_number)
);
CREATE INDEX IF NOT EXISTS idx_dossier_revisions_order ON dossier_revisions(dossier_id, rev_number);
CREATE TRIGGER IF NOT EXISTS trg_dossier_revisions_no_update
BEFORE UPDATE ON dossier_revisions BEGIN SELECT RAISE(ABORT, 'dossier_revisions is append-only'); END;
CREATE TRIGGER IF NOT EXISTS trg_dossier_revisions_no_delete
BEFORE DELETE ON dossier_revisions BEGIN SELECT RAISE(ABORT, 'dossier_revisions is append-only'); END;

CREATE TABLE IF NOT EXISTS dossier_source_snapshots (
  snapshot_id TEXT PRIMARY KEY, dossier_id TEXT NOT NULL REFERENCES dossiers(dossier_id),
  revision_id TEXT REFERENCES dossier_revisions(revision_id), source_id TEXT NOT NULL,
  source_name TEXT NOT NULL, source_type TEXT NOT NULL, source_url TEXT NOT NULL,
  snapshot_uri TEXT NOT NULL, content_hash TEXT NOT NULL, source_published_at TEXT,
  ingested_at TEXT NOT NULL, rights_note TEXT,
  UNIQUE(dossier_id, source_id, content_hash)
);
CREATE INDEX IF NOT EXISTS idx_dossier_snapshots_dossier ON dossier_source_snapshots(dossier_id, ingested_at DESC);

CREATE TABLE IF NOT EXISTS market_ticks (
  symbol TEXT NOT NULL, venue TEXT NOT NULL, source TEXT NOT NULL, quote_currency TEXT NOT NULL,
  event_ts_ms INTEGER NOT NULL, ingested_at_ms INTEGER NOT NULL,
  price_basis TEXT NOT NULL CHECK (price_basis IN ('MID','LAST_TRADE','BID','ASK','INDEX')),
  bid REAL, ask REAL, mid REAL NOT NULL CHECK (mid > 0),
  PRIMARY KEY(symbol, venue, source, quote_currency, event_ts_ms, price_basis)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_market_ticks_lookup ON market_ticks(symbol, venue, quote_currency, event_ts_ms);

CREATE TABLE IF NOT EXISTS reaction_windows (
  dossier_id TEXT NOT NULL REFERENCES dossiers(dossier_id), symbol TEXT NOT NULL,
  venue TEXT NOT NULL, source TEXT NOT NULL, quote_currency TEXT NOT NULL,
  window_label TEXT NOT NULL CHECK (window_label IN ('T+1m','T+5m','T+15m','T+1h','T+4h','T+24h')),
  target_ts_ms INTEGER NOT NULL, status TEXT NOT NULL CHECK (status IN ('PENDING','RECORDED','MISSING')),
  observed_ts_ms INTEGER, observed_price REAL, delta_pct REAL, delta_bps REAL,
  evaluated_at TEXT,
  missing_reason TEXT CHECK (missing_reason IS NULL OR missing_reason IN ('NO_TICK_IN_TOLERANCE','VENUE_DISCONNECTED','MARKET_CLOSED','SOURCE_UNAVAILABLE','INVALID_PRICE')),
  PRIMARY KEY(dossier_id, symbol, venue, source, quote_currency, window_label),
  CHECK ((status = 'PENDING' AND evaluated_at IS NULL AND missing_reason IS NULL)
      OR (status = 'RECORDED' AND observed_ts_ms IS NOT NULL AND observed_price IS NOT NULL AND evaluated_at IS NOT NULL AND missing_reason IS NULL)
      OR (status = 'MISSING' AND evaluated_at IS NOT NULL AND missing_reason IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_reaction_pending ON reaction_windows(status, target_ts_ms) WHERE status = 'PENDING';

CREATE TABLE IF NOT EXISTS user_dossier_state (
  user_id TEXT NOT NULL, dossier_id TEXT NOT NULL REFERENCES dossiers(dossier_id),
  bookmarked INTEGER NOT NULL DEFAULT 0 CHECK (bookmarked IN (0,1)), read_at TEXT,
  custom_tags_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(custom_tags_json) AND json_type(custom_tags_json) = 'array'),
  PRIMARY KEY(user_id, dossier_id)
);
CREATE TABLE IF NOT EXISTS thesis_notes (
  note_id TEXT PRIMARY KEY, user_id TEXT NOT NULL,
  dossier_id TEXT NOT NULL REFERENCES dossiers(dossier_id), created_at TEXT NOT NULL,
  payload_json TEXT NOT NULL CHECK (json_valid(payload_json) AND json_type(payload_json) = 'object')
);
CREATE INDEX IF NOT EXISTS idx_thesis_user_dossier ON thesis_notes(user_id, dossier_id, created_at DESC);

CREATE TRIGGER IF NOT EXISTS trg_dossier_source_snapshots_no_update
BEFORE UPDATE ON dossier_source_snapshots BEGIN SELECT RAISE(ABORT, 'dossier_source_snapshots is append-only'); END;
CREATE TRIGGER IF NOT EXISTS trg_dossier_source_snapshots_no_delete
BEFORE DELETE ON dossier_source_snapshots BEGIN SELECT RAISE(ABORT, 'dossier_source_snapshots is append-only'); END;
