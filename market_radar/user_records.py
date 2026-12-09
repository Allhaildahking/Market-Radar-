"""User-owned Dossier records with mandatory verified-principal scoping."""
import json
from .auth_context import require_verified_user_id


def _sql(dialect: str, sqlite_sql: str, postgres_sql: str) -> str:
    if dialect == "sqlite":
        return sqlite_sql
    if dialect == "postgres":
        return postgres_sql
    raise ValueError("dialect must be 'sqlite' or 'postgres'")


def get_user_dossier_state(connection, principal, dossier_id: str, *, dialect="sqlite"):
    user_id = require_verified_user_id(principal)
    query = _sql(dialect,
        "SELECT dossier_id,bookmarked,read_at,custom_tags_json FROM user_dossier_state WHERE user_id=? AND dossier_id=?",
        "SELECT dossier_id,bookmarked,read_at,custom_tags_json FROM market_radar.user_dossier_state WHERE user_id=%s AND dossier_id=%s")
    row = connection.execute(query, (user_id, dossier_id)).fetchone()
    if row is None:
        return None
    tags = row[3]
    if isinstance(tags, str):
        tags = json.loads(tags)
    return {"dossier_id": row[0], "bookmarked": bool(row[1]), "read_at": row[2], "custom_tags": tags}


def upsert_user_dossier_state(connection, principal, dossier_id: str, *, bookmarked=False,
                              read_at=None, custom_tags=(), dialect="sqlite"):
    user_id = require_verified_user_id(principal)
    tags = json.dumps(list(custom_tags), separators=(",", ":"))
    query = _sql(dialect,
        """INSERT INTO user_dossier_state(user_id,dossier_id,bookmarked,read_at,custom_tags_json)
           VALUES(?,?,?,?,?) ON CONFLICT(user_id,dossier_id) DO UPDATE SET
           bookmarked=excluded.bookmarked,read_at=excluded.read_at,custom_tags_json=excluded.custom_tags_json""",
        """INSERT INTO market_radar.user_dossier_state(user_id,dossier_id,bookmarked,read_at,custom_tags_json)
           VALUES(%s,%s,%s,%s,%s::jsonb) ON CONFLICT(user_id,dossier_id) DO UPDATE SET
           bookmarked=EXCLUDED.bookmarked,read_at=EXCLUDED.read_at,custom_tags_json=EXCLUDED.custom_tags_json""")
    connection.execute(query, (user_id, dossier_id, bool(bookmarked), read_at, tags))


def list_user_thesis_notes(connection, principal, dossier_id: str, *, dialect="sqlite"):
    user_id = require_verified_user_id(principal)
    query = _sql(dialect,
        "SELECT note_id,created_at,payload_json FROM thesis_notes WHERE user_id=? AND dossier_id=? ORDER BY created_at DESC",
        "SELECT note_id,created_at,payload_json FROM market_radar.thesis_notes WHERE user_id=%s AND dossier_id=%s ORDER BY created_at DESC")
    rows = connection.execute(query, (user_id, dossier_id)).fetchall()
    return [{"note_id": row[0], "created_at": row[1],
             "payload": json.loads(row[2]) if isinstance(row[2], str) else row[2]} for row in rows]


def delete_user_thesis_note(connection, principal, note_id: str, *, dialect="sqlite") -> bool:
    user_id = require_verified_user_id(principal)
    query = _sql(dialect,
        "DELETE FROM thesis_notes WHERE user_id=? AND note_id=?",
        "DELETE FROM market_radar.thesis_notes WHERE user_id=%s AND note_id=%s")
    cursor = connection.execute(query, (user_id, note_id))
    return cursor.rowcount == 1
