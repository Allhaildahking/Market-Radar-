import asyncio
from types import SimpleNamespace

from market_radar import runner
from market_radar import telegram as telegram_module


def test_supervisor_records_failure_and_stops_cleanly():
    hub = SimpleNamespace(worker_health={})
    attempts = 0

    async def worker():
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("upstream failed")
        raise asyncio.CancelledError()

    async def exercise():
        try:
            await runner.supervise_worker("test-worker", worker, hub)
        except asyncio.CancelledError:
            pass

    asyncio.run(exercise())
    state = hub.worker_health["test-worker"]
    assert attempts == 2
    assert state["restart_count"] == 1
    assert state["consecutive_failures"] == 1
    assert state["last_error_type"] == "RuntimeError"
    assert state["status"] == "stopped"


def test_telegram_outbox_health_records_success(monkeypatch):
    monkeypatch.setattr(
        telegram_module, "telegram_alert_eligibility",
        lambda _item: (True, "eligible", False),
    )

    class FakeStore:
        def __init__(self):
            self.pending_calls = 0
            self.sent = False

        def recover_inflight_telegram_alerts(self, _boot_at):
            return 0

        def expire_stale_telegram_alerts(self, _age):
            return 0

        def pending_telegram_alerts(self, _limit):
            self.pending_calls += 1
            if self.pending_calls == 1:
                return [{"alert_id": "alert-1", "message": "hello", "attempts": 0,
                         "item": {"id": "alert-1"}}]
            raise asyncio.CancelledError()

        def recent_telegram_sent_count(self):
            return 0

        def claim_telegram_alert(self, _alert_id):
            return True

        def mark_telegram_alert_sent(self, _alert_id):
            self.sent = True

    class FakeTelegram:
        enabled = True

        async def send(self, _message):
            return {"message_id": 1}

    hub = SimpleNamespace(telegram_health={
        "status": "starting", "sent_total": 0, "rejected_total": 0,
        "unknown_total": 0, "filtered_total": 0, "outbox_read_failures": 0,
        "consecutive_failures": 0,
    })
    store = FakeStore()

    async def exercise():
        try:
            await telegram_module.telegram_outbox_worker(
                store, FakeTelegram(), poll_interval=0, hub=hub
            )
        except asyncio.CancelledError:
            pass

    asyncio.run(exercise())
    assert store.sent is True
    assert hub.telegram_health["sent_total"] == 1
    assert hub.telegram_health["status"] == "healthy"
    assert hub.telegram_health["consecutive_failures"] == 0
    assert hub.telegram_health["last_success_at"]
