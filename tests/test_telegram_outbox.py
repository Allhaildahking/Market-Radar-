from market_radar.storage import Store


def test_telegram_outbox_is_durable_deduplicated_and_acknowledged(tmp_path):
    database = str(tmp_path / "telegram-outbox.sqlite3")
    store = Store(database)
    assert store.enqueue_telegram_alert("alert-1", "hello") is True
    assert store.enqueue_telegram_alert("alert-1", "duplicate") is False
    store.close()

    reopened = Store(database)
    pending = reopened.pending_telegram_alerts()
    assert len(pending) == 1
    assert pending[0]["alert_id"] == "alert-1"
    assert pending[0]["message"] == "hello"

    reopened.retry_telegram_alert("alert-1", "temporary network failure", 1)
    with reopened._lock:
        reopened.db.execute(
            "UPDATE telegram_outbox SET next_attempt_at = ? WHERE alert_id = ?",
            ("2000-01-01T00:00:00+00:00", "alert-1"),
        )
        reopened.db.commit()
    retried = reopened.pending_telegram_alerts()
    assert retried[0]["attempts"] == 1
    reopened.mark_telegram_alert_sent("alert-1")
    assert reopened.pending_telegram_alerts() == []
    reopened.close()


def test_outbox_worker_retries_failed_delivery_and_marks_success(monkeypatch):
    import asyncio
    from market_radar.telegram import telegram_outbox_worker

    class FakeStore:
        def __init__(self):
            self.alert = {"alert_id": "retry-me", "message": "important alert", "attempts": 0}
            self.status = "pending"
            self.errors = []

        def pending_telegram_alerts(self, limit=25):
            return [dict(self.alert)] if self.status == "pending" else []

        def retry_telegram_alert(self, alert_id, error, delay_seconds):
            self.alert["attempts"] += 1
            self.errors.append((error, delay_seconds))

        def mark_telegram_alert_sent(self, alert_id):
            self.status = "sent"

    class FlakyTelegram:
        def __init__(self):
            self.calls = 0

        async def send(self, message):
            self.calls += 1
            if self.calls == 1:
                raise OSError("temporary network failure")

    async def scenario():
        store = FakeStore()
        telegram = FlakyTelegram()
        sleeps = 0

        async def stop_after_success(_seconds):
            nonlocal sleeps
            sleeps += 1
            if sleeps >= 2:
                raise asyncio.CancelledError

        monkeypatch.setattr(asyncio, "sleep", stop_after_success)
        try:
            await telegram_outbox_worker(store, telegram)
        except asyncio.CancelledError:
            pass

        assert telegram.calls == 2
        assert store.alert["attempts"] == 1
        assert store.status == "sent"
        assert store.errors and store.errors[0][1] == 15

    asyncio.run(scenario())


def test_story_and_telegram_outbox_insert_are_atomic(tmp_path):
    import sqlite3
    import pytest

    store = Store(str(tmp_path / "atomic-outbox.sqlite3"))
    item = {
        "id": "atomic-story-1", "source": "Test RSS", "title": "Fed raises interest rates",
        "link": "https://example.com/fed", "published": "2026-12-09T10:00:00+00:00",
        "detected": "2026-12-09T10:00:01+00:00", "level": "HIGH",
    }
    with store._lock:
        store.db.execute(
            """CREATE TRIGGER fail_outbox_insert BEFORE INSERT ON telegram_outbox
               BEGIN SELECT RAISE(ABORT, 'simulated outbox write failure'); END"""
        )
        store.db.commit()
    with pytest.raises(sqlite3.IntegrityError):
        store.save_item_and_enqueue_telegram_alert(item, "alert")
    assert store.has_seen("atomic-story-1") is False
    with store._lock:
        store.db.execute("DROP TRIGGER fail_outbox_insert")
        store.db.commit()
    assert store.save_item_and_enqueue_telegram_alert(item, "alert") is True
    assert store.save_item_and_enqueue_telegram_alert(item, "duplicate") is False
    assert store.has_seen("atomic-story-1") is True
    pending = store.pending_telegram_alerts()
    assert len(pending) == 1
    assert pending[0]["message"] == "alert"
    store.close()


def test_live_x_and_discovery_sources_use_the_same_durable_outbox(tmp_path, monkeypatch):
    import asyncio
    from datetime import datetime, timezone
    from market_radar.cross_source import publish_source_event
    from market_radar.stream import EventHub

    async def scenario():
        monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
        monkeypatch.setenv("TELEGRAM_CHAT_ID", "test-chat")
        store = Store(str(tmp_path / "all-source-outbox.sqlite3"))
        now = datetime.now(timezone.utc).isoformat()
        item = {
            "id": "x-live-story", "source": "X @market_account",
            "title": "Bitcoin crashes 20% after major liquidation",
            "summary": "A live market-moving post", "link": "https://x.com/market_account/status/1",
            "published": now, "detected": now, "level": "HIGH", "score": 75,
            "assets": ["CRYPTO"], "reason": "crypto drawdown",
            "transport": "rss", "platform": "x", "event_type": "news",
        }
        await publish_source_event(item, store, EventHub())
        pending = store.pending_telegram_alerts()
        assert len(pending) == 1
        assert pending[0]["alert_id"] == "x-live-story"
        assert "Bitcoin crashes 20%" in pending[0]["message"]
        store.close()

    asyncio.run(scenario())


def test_postgres_story_and_alert_are_committed_together():
    import os
    import uuid
    import pytest

    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        pytest.skip("PostgreSQL integration service is not configured")
    from market_radar.postgres_storage import PostgresStore

    store = PostgresStore(database_url)
    story_id = "atomic-pg-" + uuid.uuid4().hex
    item = {
        "id": story_id, "source": "Test RSS", "title": "Fed raises interest rates",
        "link": "https://example.com/fed", "published": "2026-12-09T10:00:00+00:00",
        "detected": "2026-12-09T10:00:01+00:00", "level": "HIGH",
    }
    try:
        assert store.save_item_and_enqueue_telegram_alert(item, "atomic postgres alert") is True
        assert store.save_item_and_enqueue_telegram_alert(item, "duplicate") is False
        pending = store.pending_telegram_alerts(100)
        matching = [row for row in pending if row["alert_id"] == story_id]
        assert len(matching) == 1
        assert matching[0]["message"] == "atomic postgres alert"
    finally:
        store._execute("DELETE FROM telegram_outbox WHERE alert_id=%s", (story_id,))
        store._execute("DELETE FROM seen WHERE item_id=%s", (story_id,))
        store.close()


def test_outbox_expires_stale_pending_alerts(tmp_path):
    from datetime import datetime, timedelta, timezone

    store = Store(str(tmp_path / "stale-outbox.sqlite3"))
    store.enqueue_telegram_alert("old-alert", "old message")
    with store._lock:
        old = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
        store.db.execute("UPDATE telegram_outbox SET created_at=? WHERE alert_id=?", (old, "old-alert"))
        store.db.commit()
    assert store.expire_stale_telegram_alerts(6) == 1
    assert store.pending_telegram_alerts() == []
    with store._lock:
        status = store.db.execute("SELECT status FROM telegram_outbox WHERE alert_id=?", ("old-alert",)).fetchone()[0]
    assert status == "expired"
    store.close()


def test_unconfigured_telegram_does_not_enqueue_live_story(tmp_path, monkeypatch):
    import asyncio
    from datetime import datetime, timezone
    from market_radar.cross_source import publish_source_event
    from market_radar.stream import EventHub

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "")

    async def scenario():
        store = Store(str(tmp_path / "no-telegram-outbox.sqlite3"))
        now = datetime.now(timezone.utc).isoformat()
        item = {
            "id": "no-telegram-story", "source": "Test publisher",
            "title": "Federal Reserve makes emergency rate decision",
            "summary": "Fresh publisher report", "link": "https://example.com/fed",
            "published": now, "detected": now, "level": "HIGH", "score": 90,
            "assets": ["USD"], "reason": "central bank decision", "event_type": "news",
        }
        await publish_source_event(item, store, EventHub())
        assert store.has_seen("no-telegram-story")
        assert store.pending_telegram_alerts() == []
        store.close()

    asyncio.run(scenario())
