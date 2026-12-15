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
    assert reopened.claim_telegram_alert("alert-1") is True
    reopened.mark_telegram_alert_sent("alert-1")
    assert reopened.pending_telegram_alerts() == []
    reopened.close()

    restarted = Store(database)
    assert restarted.pending_telegram_alerts() == []
    with restarted._lock:
        status = restarted.db.execute("SELECT status FROM telegram_outbox WHERE alert_id=?", ("alert-1",)).fetchone()[0]
    assert status == "sent"
    restarted.close()


def test_restart_quarantines_inflight_alert_without_replaying(tmp_path):
    database = str(tmp_path / "telegram-restart.sqlite3")
    store = Store(database)
    from datetime import datetime, timedelta, timezone
    store.enqueue_telegram_alert("inflight", "message")
    assert store.claim_telegram_alert("inflight") is True
    store.enqueue_telegram_alert("legacy-pending", "previous version may have sent this")
    old_created = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat()
    with store._lock:
        store.db.execute("UPDATE telegram_outbox SET created_at=? WHERE alert_id=?", (old_created, "legacy-pending"))
        store.db.commit()
    store.close()

    restarted = Store(database)
    boot_at = datetime.now(timezone.utc).isoformat()
    assert restarted.recover_inflight_telegram_alerts(boot_at) == 2
    assert restarted.pending_telegram_alerts() == []
    with restarted._lock:
        statuses = dict(restarted.db.execute("SELECT alert_id,status FROM telegram_outbox").fetchall())
    assert statuses == {"inflight": "unknown", "legacy-pending": "unknown"}
    restarted.close()


def test_outbox_worker_retries_explicit_rejection_and_acknowledges_success(monkeypatch):
    import asyncio
    from datetime import datetime, timezone
    from market_radar.telegram import telegram_outbox_worker, TelegramRejected

    class FakeStore:
        def __init__(self):
            now = datetime.now(timezone.utc).isoformat()
            self.alert = {
                "alert_id": "retry-me", "message": "important alert", "attempts": 0,
                "item": {"title": "Federal Reserve cuts policy rate unexpectedly",
                         "source": "Reuters", "source_url": "https://www.reuters.com/markets/",
                         "published": now, "detected": now, "level": "HIGH", "score": 92,
                         "summary": "The Federal Reserve announced an unexpected policy-rate cut."}
            }
            self.status = "pending"
            self.errors = []
            self.recovered = 0

        def recover_inflight_telegram_alerts(self, boot_at=None):
            self.recovered += 1
            return 0

        def expire_stale_telegram_alerts(self, age):
            return 0

        def pending_telegram_alerts(self, limit=25):
            return [dict(self.alert)] if self.status == "pending" else []

        def claim_telegram_alert(self, alert_id):
            if self.status != "pending":
                return False
            self.status = "sending"
            return True

        def retry_telegram_alert(self, alert_id, error, delay_seconds):
            self.alert["attempts"] += 1
            self.errors.append((error, delay_seconds))
            self.status = "pending"

        def mark_telegram_alert_sent(self, alert_id):
            self.status = "sent"

        def mark_telegram_alert_unknown(self, alert_id, reason):
            self.status = "unknown"

        def mark_telegram_alert_filtered(self, alert_id, reason):
            self.status = "filtered"

        def recent_telegram_sent_count(self):
            return 0

    class FlakyTelegram:
        enabled = True
        def __init__(self):
            self.calls = 0

        async def send(self, message):
            self.calls += 1
            if self.calls == 1:
                raise TelegramRejected("Telegram returned ok=false")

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
        assert store.recovered == 1
        assert store.errors and store.errors[0][1] == 15

    asyncio.run(scenario())


def test_worker_quarantines_ambiguous_send_result_instead_of_replaying(monkeypatch):
    import asyncio
    from datetime import datetime, timezone
    from market_radar.telegram import telegram_outbox_worker

    class Store:
        def __init__(self):
            now = datetime.now(timezone.utc).isoformat()
            self.status = "pending"
            self.alert = {"alert_id": "ambiguous", "message": "alert", "attempts": 0,
                "item": {"title": "Federal Reserve cuts policy rate unexpectedly",
                         "source": "Reuters", "source_url": "https://www.reuters.com/markets/",
                         "published": now, "detected": now, "level": "HIGH", "score": 92,
                         "summary": "The Federal Reserve announced an unexpected policy-rate cut."}}
        def recover_inflight_telegram_alerts(self, boot_at=None): return 0
        def expire_stale_telegram_alerts(self, age): return 0
        def pending_telegram_alerts(self, limit=25):
            return [dict(self.alert)] if self.status == "pending" else []
        def claim_telegram_alert(self, alert_id): self.status = "sending"; return True
        def mark_telegram_alert_unknown(self, alert_id, reason): self.status = "unknown"
        def mark_telegram_alert_filtered(self, alert_id, reason): self.status = "filtered"
        def recent_telegram_sent_count(self): return 0

    class LostResponse:
        enabled = True
        def __init__(self): self.calls = 0
        async def send(self, message):
            self.calls += 1
            raise OSError("connection dropped after request")

    async def scenario():
        store, telegram = Store(), LostResponse()
        sleeps = 0
        async def stop(_seconds):
            nonlocal sleeps
            sleeps += 1
            if sleeps >= 2: raise asyncio.CancelledError
        monkeypatch.setattr(asyncio, "sleep", stop)
        try: await telegram_outbox_worker(store, telegram)
        except asyncio.CancelledError: pass
        assert telegram.calls == 1
        assert store.status == "unknown"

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
            "id": "x-live-story", "source": "X @federalreserve",
            "title": "Bitcoin crashes 20% after major market-wide liquidation wave hits exchanges",
            "summary": "A live market-moving post", "link": "https://x.com/market_account/status/1",
            "published": now, "detected": now, "level": "HIGH", "score": 75,
            "assets": ["CRYPTO"], "reason": "crypto drawdown",
            "transport": "rss", "platform": "x", "event_type": "news",
            "source_type": "configured_official_x_account", "is_original_source": True,
            "verification_status": "VERIFIED_OFFICIAL_ACCOUNT",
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
        assert store.claim_telegram_alert(story_id) is True
        store.mark_telegram_alert_sent(story_id)
        assert not [row for row in store.pending_telegram_alerts(100) if row["alert_id"] == story_id]
        store.close()

        restarted = PostgresStore(database_url)
        assert not [row for row in restarted.pending_telegram_alerts(100) if row["alert_id"] == story_id]
        status = restarted._execute("SELECT status FROM telegram_outbox WHERE alert_id=%s", (story_id,), "one")
        assert status[0] == "sent"
        restarted._execute("DELETE FROM telegram_outbox WHERE alert_id=%s", (story_id,))
        restarted._execute("DELETE FROM seen WHERE item_id=%s", (story_id,))
        restarted.close()
    except Exception:
        try:
            store._execute("DELETE FROM telegram_outbox WHERE alert_id=%s", (story_id,))
            store._execute("DELETE FROM seen WHERE item_id=%s", (story_id,))
            store.close()
        except Exception:
            pass
        raise




def test_postgres_idle_mode_expires_pending_alerts_after_ten_minutes():
    import asyncio
    import os
    from datetime import datetime, timedelta, timezone
    import pytest
    from market_radar.postgres_storage import PostgresStore

    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        pytest.skip("Postgres integration test requires DATABASE_URL")
    store = PostgresStore(database_url)
    story_id = "stale-" + datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f")
    item = {
        "id": story_id, "dedupe_key": story_id, "title": "Stale test story from Reuters",
        "source": "Reuters", "source_url": "https://www.reuters.com/test/stale",
        "published": (datetime.now(timezone.utc) - timedelta(minutes=20)).isoformat(),
        "detected": datetime.now(timezone.utc).isoformat(),
    }
    try:
        store.save_item_and_enqueue_telegram_alert(item, "stale test alert")
        old_created = (datetime.now(timezone.utc) - timedelta(minutes=20)).isoformat()
        store._execute("UPDATE telegram_outbox SET created_at=%s WHERE alert_id=%s", (old_created, story_id))
        asyncio.run(store.enable_idle_mode())
        asyncio.run(store.write("expire_stale_telegram_alerts", 10))
        status = store._execute("SELECT status FROM telegram_outbox WHERE alert_id=%s", (story_id,), "one")
        assert status[0] == "expired"
    finally:
        store._execute("DELETE FROM telegram_outbox WHERE alert_id=%s", (story_id,))
        store._execute("DELETE FROM seen WHERE item_id=%s", (story_id,))
        store.close()

def test_alert_policy_rejects_unverified_social_stale_and_keyword_only_items():
    from datetime import datetime, timedelta, timezone
    from market_radar.telegram import telegram_alert_eligibility

    now = datetime.now(timezone.utc)
    base = {
        "title": "Federal Reserve cuts policy rate unexpectedly after emergency meeting",
        "summary": "A major policy decision with direct market implications.",
        "source": "Reuters", "source_url": "https://www.reuters.com/markets/",
        "published": now.isoformat(), "detected": now.isoformat(),
        "level": "HIGH", "score": 92,
    }
    assert telegram_alert_eligibility(base, now)[0] is True

    social = dict(base, source="Bluesky @random.bsky.social",
                  source_url="https://bsky.social/profile/random", platform="bluesky")
    assert telegram_alert_eligibility(social, now)[0] is False

    stale = dict(base, published=(now - timedelta(minutes=11)).isoformat())
    assert telegram_alert_eligibility(stale, now)[0] is False

    keyword_only = dict(base, title="Federal Reserve discusses rates and inflation during routine policy remarks")
    assert telegram_alert_eligibility(keyword_only, now)[0] is False



def test_official_releases_do_not_consume_the_five_per_hour_cap(tmp_path):
    from datetime import datetime, timezone

    store = Store(str(tmp_path / "telegram-cap.sqlite3"))
    now = datetime.now(timezone.utc).isoformat()
    normal = {
        "id": "normal-alert", "dedupe_key": "normal-alert", "title": "Federal Reserve cuts policy rate unexpectedly",
        "source": "Reuters", "source_url": "https://www.reuters.com/markets/",
        "published": now, "telegram_alert_policy": {"official_release": False},
    }
    official = {
        "id": "official-alert", "dedupe_key": "official-alert", "title": "US BLS publishes November Consumer Price Index report",
        "source": "US BLS CPI", "source_url": "https://www.bls.gov/news.release/cpi.htm",
        "published": now, "telegram_alert_policy": {"official_release": True},
    }
    for item in (normal, official):
        assert store.save_item_and_enqueue_telegram_alert(item, item["id"])
        assert store.claim_telegram_alert(item["id"])
        store.mark_telegram_alert_sent(item["id"])
    assert store.recent_telegram_sent_count() == 1
    store.close()


def test_official_release_bypasses_cap_even_when_ordinary_alert_is_ahead(monkeypatch):
    import asyncio
    from datetime import datetime, timezone
    from market_radar.telegram import telegram_outbox_worker

    now = datetime.now(timezone.utc).isoformat()
    ordinary = {"alert_id": "ordinary", "message": "ordinary alert", "attempts": 0,
        "item": {"title": "Federal Reserve cuts policy rate unexpectedly after emergency meeting",
                 "source": "Reuters", "source_url": "https://www.reuters.com/markets/",
                 "published": now, "level": "HIGH", "score": 92,
                 "summary": "The Federal Reserve announced an unexpected policy-rate cut."}}
    official = {"alert_id": "official", "message": "official CPI release", "attempts": 0,
        "item": {"title": "US BLS publishes November Consumer Price Index report",
                 "source": "US BLS CPI", "source_url": "https://www.bls.gov/news.release/cpi.htm",
                 "published": now, "level": "HIGH", "score": 90, "feed_category": "economic_data",
                 "summary": "Official monthly consumer price index release."}}

    class StoreFake:
        def __init__(self): self.status = {"ordinary": "pending", "official": "pending"}
        def recover_inflight_telegram_alerts(self, boot_at=None): return 0
        def expire_stale_telegram_alerts(self, age): return 0
        def pending_telegram_alerts(self, limit=25):
            return [dict(a) for a in (ordinary, official) if self.status[a["alert_id"]] == "pending"]
        def claim_telegram_alert(self, alert_id):
            if self.status[alert_id] != "pending": return False
            self.status[alert_id] = "sending"; return True
        def mark_telegram_alert_sent(self, alert_id): self.status[alert_id] = "sent"
        def mark_telegram_alert_unknown(self, alert_id, reason): self.status[alert_id] = "unknown"
        def mark_telegram_alert_filtered(self, alert_id, reason): self.status[alert_id] = "filtered"
        def recent_telegram_sent_count(self): return 5

    class TelegramFake:
        enabled = True
        def __init__(self): self.sent = []
        async def send(self, message): self.sent.append(message)

    async def scenario():
        store, telegram = StoreFake(), TelegramFake()
        sleeps = 0
        async def stop(_seconds):
            nonlocal sleeps
            sleeps += 1
            if sleeps >= 1: raise asyncio.CancelledError
        monkeypatch.setattr(asyncio, "sleep", stop)
        try: await telegram_outbox_worker(store, telegram)
        except asyncio.CancelledError: pass
        assert telegram.sent == ["official CPI release"]
        assert store.status == {"ordinary": "pending", "official": "sent"}

    asyncio.run(scenario())

def test_major_official_economic_release_is_rate_cap_exempt():
    from datetime import datetime, timezone
    from market_radar.telegram import telegram_alert_eligibility

    now = datetime.now(timezone.utc)
    item = {
        "title": "US BLS publishes November Consumer Price Index report",
        "summary": "The official monthly consumer price index release.",
        "source": "US BLS CPI", "source_url": "https://www.bls.gov/news.release/cpi.htm",
        "published": now.isoformat(), "detected": now.isoformat(),
        "level": "HIGH", "score": 90, "feed_category": "economic_data",
    }
    allowed, reason, official_release = telegram_alert_eligibility(item, now)
    assert allowed is True, reason
    assert official_release is True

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



def test_generic_market_headline_is_never_telegram_high():
    from datetime import datetime, timezone
    from market_radar.telegram import telegram_alert_eligibility

    now = datetime.now(timezone.utc)
    item = {
        "title": "US, Vietnam sign trade deal that includes Boeing planes and end to nearly all tariffs on US goods",
        "summary": "A general market headline.",
        "source": "AP News",
        "source_url": "https://apnews.com/article/example",
        "published": now.isoformat(),
        "level": "HIGH",
        "score": 90,
        "reason": "General market headline",
        "assets": ["GENERAL MARKETS"],
    }
    allowed, reason, _ = telegram_alert_eligibility(item, now)
    assert allowed is False
    assert "generic market headline" in reason
    revised_reason = dict(item, reason="General market headline; insufficient specificity for HIGH impact")
    assert telegram_alert_eligibility(revised_reason, now)[0] is False


def test_delivery_timestamp_is_persisted_with_story(tmp_path):
    from market_radar.storage import Store

    store = Store(str(tmp_path / "delivery-timestamps.sqlite3"))
    item = {
        "id": "delivery-timestamp-story",
        "dedupe_key": "delivery-timestamp-story",
        "source": "Reuters",
        "title": "Federal Reserve cuts policy rate unexpectedly after emergency meeting",
        "link": "https://www.reuters.com/markets/example",
        "published": "2026-12-15T10:00:00+00:00",
        "detected": "2026-12-15T10:00:01+00:00",
        "level": "HIGH",
        "timestamps": {
            "published": "2026-12-15T10:00:00+00:00",
            "first_seen": "2026-12-15T10:00:01+00:00",
            "fetched": "2026-12-15T10:00:01+00:00",
            "classified": "2026-12-15T10:00:01.100+00:00",
        },
    }
    assert store.save_item_and_enqueue_telegram_alert(item, "test alert")
    assert store.claim_telegram_alert("delivery-timestamp-story")
    store.mark_telegram_alert_sent("delivery-timestamp-story")
    saved = next(row for row in store.latest_items(10) if row["id"] == "delivery-timestamp-story")
    assert saved["timestamps"]["stored"]
    assert saved["timestamps"]["delivered"]
    store.close()



def test_ap_vietnam_trade_story_is_blocked_by_ten_minute_publication_gate():
    from datetime import datetime
    from market_radar.telegram import telegram_alert_eligibility

    story = {
        "title": "US, Vietnam sign trade deal that includes Boeing planes and end to nearly all tariffs on US goods - AP News",
        "summary": "The agreement includes a purchase of Boeing aircraft and tariff changes.",
        "source": "AP News",
        "source_url": "https://apnews.com/article/example",
        "published": "2026-12-14T20:54:00+00:00",
        "level": "MEDIUM",
        "score": 64,
        "reason": "trade agreement",
    }
    detected = datetime.fromisoformat("2026-12-14T21:49:34+00:00")
    allowed, reason, _ = telegram_alert_eligibility(story, detected)
    assert allowed is False
    assert "older than 10 minutes" in reason

    still_fresh = dict(story, published="2026-12-14T21:42:00+00:00")
    allowed, reason, _ = telegram_alert_eligibility(still_fresh, detected)
    assert allowed is True, reason
