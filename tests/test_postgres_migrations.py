import os

import pytest

from market_radar.intelligence_migrations import apply_postgres_intelligence_migration
from market_radar.postgres_storage import PostgresStore


def test_postgres_intelligence_migration_applies_idempotently():
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        pytest.skip("PostgreSQL integration service is not configured")
    store = PostgresStore(database_url)
    try:
        with store.pool.connection() as connection:
            apply_postgres_intelligence_migration(connection)
            apply_postgres_intelligence_migration(connection)
        row = store._execute(
            "SELECT to_regclass('market_radar.dossiers')",
            fetch="one",
        )
        assert row and row[0] == "market_radar.dossiers"
    finally:
        store.close()
