import json
import sqlite3
from pathlib import Path
from market_radar.auth_context import VerifiedPrincipal
from market_radar.user_records import (
    delete_user_thesis_note, get_user_dossier_state,
    list_user_thesis_notes, upsert_user_dossier_state,
)

ROOT = Path(__file__).resolve().parents[1]


def test_user_records_are_scoped_to_verified_principal():
    db = sqlite3.connect(":memory:")
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript((ROOT / "migrations/sqlite/001_intelligence_foundation_v1_1.sql").read_text())
    db.execute("""INSERT INTO dossiers
        (dossier_id,cluster_key,category,impact_tier,editorial_status,
         ingested_at,last_updated_at,payload_json)
        VALUES ('d1','c1','MACRO','HIGH','CURRENT','2026-12-09T00:00:00Z',
                '2026-12-09T00:00:00Z','{}')""")
    db.execute("INSERT INTO thesis_notes VALUES (?,?,?,?,?)",
               ("n1","user-a","d1","2026-12-09T00:00:00Z",json.dumps({"decision":{"action":"SHORT"}})))
    db.execute("INSERT INTO thesis_notes VALUES (?,?,?,?,?)",
               ("n2","user-b","d1","2026-12-09T00:00:01Z",json.dumps({"decision":{"action":"LONG"}})))
    a = VerifiedPrincipal("user-a", True, True)
    b = VerifiedPrincipal("user-b", True, True)
    assert [n["note_id"] for n in list_user_thesis_notes(db,a,"d1")] == ["n1"]
    assert [n["note_id"] for n in list_user_thesis_notes(db,b,"d1")] == ["n2"]
    upsert_user_dossier_state(db,a,"d1",bookmarked=True,custom_tags=["macro"])
    assert get_user_dossier_state(db,a,"d1")["bookmarked"] is True
    assert get_user_dossier_state(db,b,"d1") is None
    assert delete_user_thesis_note(db,a,"n2") is False
    assert delete_user_thesis_note(db,a,"n1") is True
