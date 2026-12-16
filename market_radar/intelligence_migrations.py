"""Explicit, checksum-verified migration entry points for Market Radar."""
import hashlib
from pathlib import Path

MIGRATION_ROOT = Path(__file__).resolve().parents[1] / "migrations"
POSTGRES_MIGRATION = "001_intelligence_foundation_v1_1"
SQLITE_MIGRATION = "001_intelligence_foundation_v1_1"


def _migration_checksum(sql: str) -> str:
    return hashlib.sha256(sql.encode("utf-8")).hexdigest()


def _verify_checksum(version: str, expected: str, actual: str) -> None:
    if expected != actual:
        raise RuntimeError(
            f"Applied migration {version} has changed on disk; create a new migration instead of editing it"
        )


def apply_sqlite_intelligence_migration(connection) -> bool:
    """Apply the SQLite intelligence migration once and detect migration-file drift."""
    connection.execute(
        """CREATE TABLE IF NOT EXISTS schema_migrations (
            version TEXT PRIMARY KEY,
            checksum TEXT NOT NULL,
            applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    sql = (MIGRATION_ROOT / "sqlite" / f"{SQLITE_MIGRATION}.sql").read_text(encoding="utf-8")
    checksum = _migration_checksum(sql)
    existing = connection.execute(
        "SELECT checksum FROM schema_migrations WHERE version = ?", (SQLITE_MIGRATION,)
    ).fetchone()
    if existing:
        _verify_checksum(SQLITE_MIGRATION, existing[0], checksum)
        return False
    connection.executescript(sql)
    connection.execute(
        "INSERT INTO schema_migrations(version, checksum) VALUES (?, ?)",
        (SQLITE_MIGRATION, checksum),
    )
    connection.commit()
    return True


def apply_postgres_intelligence_migration(connection) -> bool:
    """Apply the PostgreSQL migration once and reject checksum drift.

    The ledger lives in the private market_radar schema. The migration itself is
    idempotent so a process interrupted before the ledger insert can safely retry.
    """
    sql = (MIGRATION_ROOT / "postgres" / f"{POSTGRES_MIGRATION}.sql").read_text(encoding="utf-8")
    checksum = _migration_checksum(sql)
    with connection.cursor() as cursor:
        cursor.execute("CREATE SCHEMA IF NOT EXISTS market_radar")
        cursor.execute(
            """CREATE TABLE IF NOT EXISTS market_radar.schema_migrations (
                version TEXT PRIMARY KEY,
                checksum TEXT NOT NULL,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        cursor.execute(
            "SELECT checksum FROM market_radar.schema_migrations WHERE version = %s",
            (POSTGRES_MIGRATION,),
        )
        existing = cursor.fetchone()
        if existing:
            _verify_checksum(POSTGRES_MIGRATION, existing[0], checksum)
            return False
        cursor.execute(sql, prepare=False)
        cursor.execute(
            "INSERT INTO market_radar.schema_migrations(version, checksum) VALUES (%s, %s)",
            (POSTGRES_MIGRATION, checksum),
        )
    return True
