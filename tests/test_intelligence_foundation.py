import importlib.util
import sqlite3
from pathlib import Path
import pytest

from market_radar.intelligence_contracts import Dossier, ReactionWindow
from market_radar.snapshots import LocalSnapshotStore, ObjectSnapshotStore

ROOT = Path(__file__).resolve().parents[1]


def test_sqlite_migration_is_idempotent_and_enforces_revision_immutability():
    db = sqlite3.connect(":memory:")
    db.execute("PRAGMA foreign_keys=ON")
    sql = (ROOT / "migrations/sqlite/001_intelligence_foundation_v1_1.sql").read_text()
    db.executescript(sql)
    db.executescript(sql)
    db.execute("""INSERT INTO dossiers
        (dossier_id,cluster_key,category,impact_tier,editorial_status,
         ingested_at,last_updated_at,payload_json)
        VALUES ('d1','c1','MACRO','HIGH','CURRENT','2026-12-09T00:00:00Z',
                '2026-12-09T00:00:00Z','{}')""")
    db.execute("""INSERT INTO dossier_revisions
        (revision_id,dossier_id,rev_number,change_type,headline,content_hash,
         raw_snapshot_ref,recorded_at)
        VALUES ('r1','d1',1,'INITIAL','Headline','sha256:abc','obj://snap/1',
                '2026-12-09T00:00:00Z')""")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        db.execute("UPDATE dossier_revisions SET headline='changed' WHERE revision_id='r1'")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        db.execute("DELETE FROM dossier_revisions WHERE revision_id='r1'")


def test_sqlite_market_tick_key_is_venue_source_and_quote_aware():
    db = sqlite3.connect(":memory:")
    db.executescript((ROOT / "migrations/sqlite/001_intelligence_foundation_v1_1.sql").read_text())
    row = ("BTCUSDT","BINANCE","ws","USDT",1000,1001,"LAST_TRADE",None,None,50000.0)
    db.execute("INSERT INTO market_ticks VALUES (?,?,?,?,?,?,?,?,?,?)", row)
    db.execute("INSERT INTO market_ticks VALUES (?,?,?,?,?,?,?,?,?,?)", ("BTCUSDT","COINBASE","ws","USD",1000,1001,"LAST_TRADE",None,None,50010.0))


def test_contract_rejects_invalid_evidence_and_missing_window_without_reason():
    with pytest.raises(ValueError, match="evidence_class"):
        Dossier("d1","c1","MACRO",{"tier":"HIGH","evidence_class":"GUESS"},
                {"ingested_at":"2026-12-09T00:00:00Z","last_updated_at":"2026-12-09T00:00:00Z"},
                {},{"status":"CURRENT","current_revision":1})
    with pytest.raises(ValueError, match="missing_reason"):
        ReactionWindow("d1","BTCUSDT","BINANCE","ws","USDT","T+15m",1000,
                       status="MISSING", evaluated_at="2026-12-09T00:00:00Z")


def test_local_snapshots_are_content_addressed_and_prod_forbidden(tmp_path):
    store = LocalSnapshotStore(tmp_path)
    a = store.put(b"original")
    b = store.put(b"original")
    assert a == b
    with pytest.raises(RuntimeError, match="forbidden"):
        LocalSnapshotStore(tmp_path / "prod", environment="production")


def test_object_snapshot_adapter_returns_durable_uri():
    seen = {}
    def upload(key, content, content_type):
        seen["key"] = key
        return "s3://market-radar/" + key
    receipt = ObjectSnapshotStore(upload).put(b"payload", content_type="text/html")
    assert receipt.snapshot_uri.startswith("s3://")
    assert seen["key"].endswith(".snapshot")


def test_source_snapshot_metadata_is_append_only():
    db = sqlite3.connect(":memory:")
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript((ROOT / "migrations/sqlite/001_intelligence_foundation_v1_1.sql").read_text())
    db.execute("""INSERT INTO dossiers
        (dossier_id,cluster_key,category,impact_tier,editorial_status,
         ingested_at,last_updated_at,payload_json)
        VALUES ('d1','c1','MACRO','HIGH','CURRENT','2026-12-09T00:00:00Z',
                '2026-12-09T00:00:00Z','{}')""")
    db.execute("""INSERT INTO dossier_source_snapshots
        (snapshot_id,dossier_id,source_id,source_name,source_type,source_url,
         snapshot_uri,content_hash,ingested_at)
        VALUES ('s1','d1','bls','BLS','OFFICIAL','https://bls.gov','s3://bucket/a',
                'sha256:abc','2026-12-09T00:00:00Z')""")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        db.execute("UPDATE dossier_source_snapshots SET rights_note='changed' WHERE snapshot_id='s1'")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        db.execute("DELETE FROM dossier_source_snapshots WHERE snapshot_id='s1'")
