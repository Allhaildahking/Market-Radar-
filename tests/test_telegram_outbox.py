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
