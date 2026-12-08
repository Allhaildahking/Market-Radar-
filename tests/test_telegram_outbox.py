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
