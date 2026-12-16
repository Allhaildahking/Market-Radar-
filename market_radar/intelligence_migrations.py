"""Explicit, checksum-verified migration entry points for Market Radar."""
import hashlib
from pathlib import Path

MIGRATION_ROOT = Path(__file__).resolve().parents[1] / "migrations"
POSTGRES_MIGRATIONS = (
    "001_intelligence_foundation_v1_1",
    "002_audit_events",
)
POSTGRES_MIGRATION = POSTGRES_MIGRATIONS[-1]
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
    """Apply every pending PostgreSQL migration and reject checksum drift."""
    applied_any = False
    with connection.cursor() as cursor:
        cursor.execute("CREATE SCHEMA IF NOT EXISTS market_radar")
        cursor.execute(
            """CREATE TABLE IF NOT EXISTS market_radar.schema_migrations (
                version TEXT PRIMARY KEY,
                checksum TEXT NOT NULL,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        for version in POSTGRES_MIGRATIONS:
            sql = (MIGRATION_ROOT / "postgres" / f"{version}.sql").read_text(encoding="utf-8")
            checksum = _migration_checksum(sql)
            cursor.execute(
                "SELECT checksum FROM market_radar.schema_migrations WHERE version = %s",
                (version,),
            )
            existing = cursor.fetchone()
            if existing:
                _verify_checksum(version, existing[0], checksum)
                continue
            # Historical migrations remain idempotent so an interrupted startup
            # can safely retry before the ledger entry is written.
            cursor.execute(sql, prepare=False)
            cursor.execute(
                "INSERT INTO market_radar.schema_migrations(version, checksum) VALUES (%s, %s)",
                (version, checksum),
            )
            applied_any = True
    return applied_any
