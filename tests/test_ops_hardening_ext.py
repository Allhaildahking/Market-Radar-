import asyncio
import sqlite3

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request

from market_radar import intelligence_migrations
from market_radar.api import cors_middleware
from market_radar.runner import storage_maintenance_cycle


def test_sqlite_migration_is_recorded_and_idempotent(tmp_path):
    connection = sqlite3.connect(tmp_path / "migration.db")

    assert intelligence_migrations.apply_sqlite_intelligence_migration(connection) is True
    assert intelligence_migrations.apply_sqlite_intelligence_migration(connection) is False

    rows = connection.execute(
        "SELECT version, checksum FROM schema_migrations"
    ).fetchall()
    assert rows == [(
        intelligence_migrations.SQLITE_MIGRATION,
        intelligence_migrations._migration_checksum(
            (intelligence_migrations.MIGRATION_ROOT / "sqlite" /
             f"{intelligence_migrations.SQLITE_MIGRATION}.sql").read_text(encoding="utf-8")
        ),
    )]


def test_sqlite_migration_rejects_checksum_drift(tmp_path, monkeypatch):
    root = tmp_path / "migrations"
    sqlite_dir = root / "sqlite"
    sqlite_dir.mkdir(parents=True)
    migration = sqlite_dir / f"{intelligence_migrations.SQLITE_MIGRATION}.sql"
    migration.write_text("CREATE TABLE first_version (id INTEGER);", encoding="utf-8")
    monkeypatch.setattr(intelligence_migrations, "MIGRATION_ROOT", root)

    connection = sqlite3.connect(tmp_path / "drift.db")
    assert intelligence_migrations.apply_sqlite_intelligence_migration(connection) is True

    migration.write_text("CREATE TABLE changed_version (id INTEGER);", encoding="utf-8")
    with pytest.raises(RuntimeError, match="create a new migration"):
        intelligence_migrations.apply_sqlite_intelligence_migration(connection)


def test_storage_maintenance_flushes_and_applies_retention(tmp_path, monkeypatch):
    class FakeStore:
        def __init__(self):
            self.flushed = 0
            self.retention_days = None

        async def flush_pending_writes(self):
            self.flushed += 1
            return 4

        def cleanup_stream_events(self, retention_days):
            self.retention_days = retention_days
            return 12

    monkeypatch.setenv("STREAM_EVENT_RETENTION_DAYS", "9")
    store = FakeStore()
    written, deleted, tick_deleted = asyncio.run(storage_maintenance_cycle(store))

    assert (written, deleted, tick_deleted) == (4, 12, 0)
    assert store.flushed == 1
    assert store.retention_days == 9


def test_read_api_token_is_not_accepted_in_query_string(monkeypatch):
    monkeypatch.setenv("MARKET_RADAR_READ_TOKEN", "test-secret")

    async def handler(_request):
        return web.json_response({"ok": True})

    async def exercise():
        request = make_mocked_request("GET", "/api/news?token=test-secret")
        response = await cors_middleware(request, handler)
        assert response.status == 401

        authorized = make_mocked_request(
            "GET", "/api/news", headers={"Authorization": "Bearer test-secret"}
        )
        response = await cors_middleware(authorized, handler)
        assert response.status == 200

    asyncio.run(exercise())
