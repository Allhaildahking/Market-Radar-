"""Explicit migration entry points for the intelligence foundation.

Migrations are kept separate from legacy store bootstrapping so deployments can
apply and verify schema changes as a controlled release step.
"""
from pathlib import Path

MIGRATION_ROOT = Path(__file__).resolve().parents[1] / "migrations"


def apply_sqlite_intelligence_migration(connection) -> None:
    connection.execute("PRAGMA foreign_keys = ON")
    sql = (MIGRATION_ROOT / "sqlite" / "001_intelligence_foundation_v1_1.sql").read_text(encoding="utf-8")
    connection.executescript(sql)


def apply_postgres_intelligence_migration(connection) -> None:
    """Apply the PostgreSQL migration using a psycopg 3 connection.

    Run with an autocommit connection and a role restricted to the private
    market_radar schema. The migration is idempotent.
    """
    sql = (MIGRATION_ROOT / "postgres" / "001_intelligence_foundation_v1_1.sql").read_text(encoding="utf-8")
    with connection.cursor() as cursor:
        cursor.execute(sql, prepare=False)
