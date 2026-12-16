"""SQLite persistence for news items and conditional source-fetch state."""
import asyncio
import json
import inspect
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from pathlib import Path
from threading import RLock


class Store:
    """Thread-safe SQLite store with explicit indexes and bounded query helpers."""

    def __init__(self, path):
        database = Path(path)
        database.parent.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self.stream_event_max_rows = max(1000, int(os.getenv("STREAM_EVENT_MAX_ROWS", "100000")))
        self.db = sqlite3.connect(str(database), check_same_thread=False, timeout=15)
        self.db.execute("PRAGMA busy_timeout = 15000")
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.execute("PRAGMA synchronous = NORMAL")
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS seen (
                item_id TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                title TEXT NOT NULL,
                link TEXT NOT NULL,
                published TEXT,
                detected TEXT NOT NULL,
                alert_level TEXT NOT NULL,
                payload TEXT
            )"""
        )
        columns = {row[1] for row in self.db.execute("PRAGMA table_info(seen)")}
        if "payload" not in columns:
            self.db.execute("ALTER TABLE seen ADD COLUMN payload TEXT")
        # Preserve pre-payload stories when upgrading an existing SQLite database.
        # Reconstruct only rows that have not already been serialized.
        self.db.execute(
            """UPDATE seen
               SET payload = json_object(
                   'id', item_id, 'source', source, 'title', title, 'link', link,
                   'published', published, 'detected', detected, 'level', alert_level
               )
               WHERE payload IS NULL"""
        )
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS source_state (
                source TEXT PRIMARY KEY,
                etag TEXT,
                modified TEXT,
                last_checked TEXT,
                last_success TEXT,
                last_error TEXT
            )"""
        )
        self.db.execute(
            "CREATE INDEX IF NOT EXISTS idx_seen_detected ON seen(detected DESC)"
        )
        if "dedupe_key" not in columns:
            self.db.execute("ALTER TABLE seen ADD COLUMN dedupe_key TEXT")
        self.db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_seen_dedupe_key ON seen(dedupe_key) WHERE dedupe_key IS NOT NULL AND dedupe_key != ''"
        )
        self.db.execute(
            "CREATE INDEX IF NOT EXISTS idx_seen_source_detected ON seen(source, detected DESC)"
        )
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS calendar_events (
                event_id TEXT PRIMARY KEY,
                starts_at TEXT NOT NULL,
                payload TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        self.db.execute(
            "CREATE INDEX IF NOT EXISTS idx_calendar_starts_at ON calendar_events(starts_at)"
        )
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS stream_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL,
                payload TEXT NOT NULL,
                created_at TEXT NOT NULL
            )"""
        )
        self.db.execute("CREATE INDEX IF NOT EXISTS idx_stream_events_created ON stream_events(created_at)")
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS market_ticks (
                symbol TEXT NOT NULL, venue TEXT NOT NULL, source TEXT NOT NULL,
                quote_currency TEXT NOT NULL, event_ts_ms INTEGER NOT NULL,
                ingested_at_ms INTEGER NOT NULL, price_basis TEXT NOT NULL,
                bid REAL, ask REAL, mid REAL NOT NULL CHECK (mid > 0),
                PRIMARY KEY(symbol, venue, source, quote_currency, event_ts_ms, price_basis)
            )"""
        )
        self.db.execute(
            "CREATE INDEX IF NOT EXISTS idx_market_ticks_lookup ON market_ticks(symbol, venue, quote_currency, event_ts_ms)"
        )
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS telegram_outbox (
                alert_id TEXT PRIMARY KEY,
                message TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                attempts INTEGER NOT NULL DEFAULT 0,
                next_attempt_at TEXT NOT NULL,
                last_error TEXT,
                created_at TEXT NOT NULL,
                sent_at TEXT
            )"""
        )
        self.db.execute("CREATE INDEX IF NOT EXISTS idx_telegram_outbox_pending ON telegram_outbox(status, next_attempt_at)")
        self.db.commit()

    def save_stream_event(self, event_type, payload):
        """Commit a delivery event and return its durable monotonic SSE cursor."""
        encoded = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
        created_at = datetime.now(timezone.utc).isoformat()
        with self._lock:
            cursor = self.db.execute(
                "INSERT INTO stream_events (event_type, payload, created_at) VALUES (?, ?, ?)",
                (str(event_type), encoded, created_at),
            )
            event_id = int(cursor.lastrowid)
            if event_id > self.stream_event_max_rows:
                cutoff = event_id - self.stream_event_max_rows
                self.db.execute("DELETE FROM stream_events WHERE event_id <= ?", (cutoff,))
            self.db.commit()
            return event_id

    def cleanup_stream_events(self, retention_days=7):
        """Delete only expired SSE history; news and calendar tables are untouched."""
        days = max(1, int(retention_days))
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        with self._lock:
            cursor = self.db.execute("DELETE FROM stream_events WHERE created_at < ?", (cutoff,))
            self.db.commit()
            return int(cursor.rowcount)

    def save_market_tick_batch(self, quotes):
        """Persist one validated minute-bucketed quote per symbol/provider."""
        from .market_ticks import normalize_market_ticks
        rows = normalize_market_ticks(quotes)
        if not rows:
            return 0
        with self._lock:
            self.db.executemany(
                """INSERT INTO market_ticks
                    (symbol,venue,source,quote_currency,event_ts_ms,ingested_at_ms,price_basis,bid,ask,mid)
                    VALUES (?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(symbol,venue,source,quote_currency,event_ts_ms,price_basis)
                    DO NOTHING""",
                rows,
            )
            self.db.commit()
        return len(rows)

    def cleanup_market_ticks(self, retention_days=30):
        """Retain minute-level market quote evidence for a bounded rolling window."""
        days = max(1, int(retention_days))
        cutoff_ms = int((datetime.now(timezone.utc) - timedelta(days=days)).timestamp() * 1000)
        with self._lock:
            cursor = self.db.execute("DELETE FROM market_ticks WHERE event_ts_ms < ?", (cutoff_ms,))
            self.db.commit()
            return int(cursor.rowcount)

    def stream_event_bounds(self):
        with self._lock:
            row = self.db.execute("SELECT COALESCE(MIN(event_id),0), COALESCE(MAX(event_id),0) FROM stream_events").fetchone()
        return {"oldest": int(row[0]), "latest": int(row[1])}

    def stream_replay_snapshot(self, after_id=0, limit=500):
        """Atomically capture a replay high-water mark and its corresponding rows."""
        limit = max(1, min(int(limit), 500))
        after_id = max(0, int(after_id))
        with self._lock:
            oldest, latest = self.db.execute(
                "SELECT COALESCE(MIN(event_id),0), COALESCE(MAX(event_id),0) FROM stream_events"
            ).fetchone()
            if after_id == 0:
                rows = self.db.execute(
                    """SELECT event_id,event_type,payload,created_at FROM (
                         SELECT event_id,event_type,payload,created_at FROM stream_events
                         WHERE event_id <= ? ORDER BY event_id DESC LIMIT ?
                       ) ORDER BY event_id ASC""", (latest, limit)
                ).fetchall()
            else:
                rows = self.db.execute(
                    """SELECT event_id,event_type,payload,created_at FROM stream_events
                       WHERE event_id > ? AND event_id <= ? ORDER BY event_id ASC LIMIT ?""",
                    (after_id, latest, limit)
                ).fetchall()
        events = []
        for event_id,event_type,payload,created_at in rows:
            try:
                events.append({"id":int(event_id),"event":event_type,
                               "data":json.loads(payload),"created_at":created_at})
            except (TypeError,json.JSONDecodeError):
                continue
        return {"oldest":int(oldest),"latest":int(latest),"events":events}

    def stream_events_after(self, after_id=0, limit=500):
        limit = max(1, min(int(limit), 500))
        with self._lock:
            rows = self.db.execute(
                "SELECT event_id,event_type,payload,created_at FROM stream_events WHERE event_id > ? ORDER BY event_id ASC LIMIT ?",
                (max(0, int(after_id)), limit)).fetchall()
        events = []
        for event_id, event_type, payload, created_at in rows:
            try:
                events.append({"id": int(event_id), "event": event_type,
                               "data": json.loads(payload), "created_at": created_at})
            except (TypeError, json.JSONDecodeError):
                continue
        return events

    def latest_stream_events(self, limit=500):
        limit = max(1, min(int(limit), 500))
        with self._lock:
            rows = self.db.execute(
                """SELECT event_id,event_type,payload,created_at FROM (
                     SELECT event_id,event_type,payload,created_at FROM stream_events
                     ORDER BY event_id DESC LIMIT ?) ORDER BY event_id ASC""",(limit,)).fetchall()
        events = []
        for event_id, event_type, payload, created_at in rows:
            try:
                events.append({"id": int(event_id), "event": event_type,
                               "data": json.loads(payload), "created_at": created_at})
            except (TypeError, json.JSONDecodeError):
                continue
        return events

    def latest_stream_events_by_type(self, event_types, limit=100):
        """Read a bounded recent slice for selected event types, independent of ticker volume."""
        kinds = list(dict.fromkeys(str(value) for value in event_types if str(value)))
        if not kinds:
            return []
        limit = max(1, min(int(limit), 10000))
        placeholders = ",".join("?" for _ in kinds)
        with self._lock:
            rows = self.db.execute(
                f"""SELECT event_id,event_type,payload,created_at FROM (
                     SELECT event_id,event_type,payload,created_at FROM stream_events
                     WHERE event_type IN ({placeholders})
                     ORDER BY event_id DESC LIMIT ?) ORDER BY event_id ASC""",
                (*kinds, limit),
            ).fetchall()
        events = []
        for event_id, event_type, payload, created_at in rows:
            try:
                events.append({"id": int(event_id), "event": event_type,
                               "data": json.loads(payload), "created_at": created_at})
            except (TypeError, json.JSONDecodeError):
                continue
        return events

    def has_seen(self, item_id):
        with self._lock:
            return self.db.execute(
                "SELECT 1 FROM seen WHERE item_id = ?", (item_id,)
            ).fetchone() is not None

    def save_item(self, item):
        """Insert once by canonical event key; return True only for a new event."""
        from .events import build_dedupe_key, as_utc
        detected = as_utc(item.get("detected")) or datetime.now(timezone.utc)
        dedupe_key = item.get("dedupe_key") or build_dedupe_key(
            item.get("title", ""), item.get("source_url") or item.get("link"), detected
        )
        item = dict(item)
        item["dedupe_key"] = dedupe_key
        item.setdefault("detected", detected.isoformat())
        item.setdefault("id", dedupe_key)
        item.setdefault("timestamps", {})["stored"] = datetime.now(timezone.utc).isoformat()
        payload = json.dumps(item, separators=(",", ":"), ensure_ascii=False)
        with self._lock:
            cursor = self.db.execute(
                """INSERT OR IGNORE INTO seen
                   (item_id, source, title, link, published, detected, alert_level, payload, dedupe_key)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    item["id"], item["source"], item["title"], item.get("link") or "",
                    item.get("published"), item["detected"], item.get("level", "LOW"),
                    payload, dedupe_key,
                ),
            )
            self.db.commit()
            return cursor.rowcount == 1

    def save_item_and_enqueue_telegram_alert(self, item, message):
        """Atomically persist a new story and its notification, so neither can be orphaned."""
        from .events import build_dedupe_key, as_utc
        detected = as_utc(item.get("detected")) or datetime.now(timezone.utc)
        item = dict(item)
        dedupe_key = item.get("dedupe_key") or build_dedupe_key(
            item.get("title", ""), item.get("source_url") or item.get("link"), detected
        )
        item["dedupe_key"] = dedupe_key
        item.setdefault("detected", detected.isoformat())
        item.setdefault("id", dedupe_key)
        item.setdefault("timestamps", {})["stored"] = datetime.now(timezone.utc).isoformat()
        payload = json.dumps(item, separators=(",", ":"), ensure_ascii=False)
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            try:
                self.db.execute("BEGIN IMMEDIATE")
                cursor = self.db.execute(
                    """INSERT OR IGNORE INTO seen
                       (item_id, source, title, link, published, detected, alert_level, payload, dedupe_key)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (item["id"], item["source"], item["title"], item.get("link") or "",
                     item.get("published"), item["detected"], item.get("level", "LOW"),
                     payload, dedupe_key),
                )
                inserted = cursor.rowcount == 1
                if inserted:
                    self.db.execute(
                        """INSERT OR IGNORE INTO telegram_outbox
                           (alert_id, message, status, attempts, next_attempt_at, created_at)
                           VALUES (?, ?, 'pending', 0, ?, ?)""",
                        (str(item["id"]), str(message), now, now),
                    )
                self.db.commit()
                return inserted
            except Exception:
                self.db.rollback()
                raise

    async def start_writer(self, max_queue_size=5000):
        """Start the process-wide single-writer queue for all SQLite mutations."""
        if getattr(self, "_write_task", None) and not self._write_task.done():
            return
        self._write_queue = asyncio.Queue(maxsize=max(1, int(max_queue_size)))
        self._writer_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="market-radar-sqlite")
        self._write_task = asyncio.create_task(self._drain_writes(), name="sqlite-single-writer")

    async def write(self, operation, *args, **kwargs):
        """Queue a supported database mutation and await its committed result."""
        allowed = {"save_item", "save_item_and_enqueue_telegram_alert", "update_item", "update_source", "save_calendar_event", "delete_calendar_event", "save_stream_event", "cleanup_stream_events", "enqueue_telegram_alert", "retry_telegram_alert", "mark_telegram_alert_sent", "expire_stale_telegram_alerts", "save_market_tick_batch"}
        if operation not in allowed:
            raise ValueError(f"Unsupported queued SQLite operation: {operation}")
        queue = getattr(self, "_write_queue", None)
        task = getattr(self, "_write_task", None)
        if queue is None or task is None or task.done():
            executor = getattr(self, "_writer_executor", None)
            if executor is None:
                self._writer_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="market-radar-sqlite")
                executor = self._writer_executor
            loop = asyncio.get_running_loop()
            return await loop.run_in_executor(executor, lambda: getattr(self, operation)(*args, **kwargs))
        future = asyncio.get_running_loop().create_future()
        await queue.put((operation, args, kwargs, future))
        return await future

    async def _drain_writes(self):
        loop = asyncio.get_running_loop()
        while True:
            command = await self._write_queue.get()
            if command is None:
                self._write_queue.task_done()
                break
            operation, args, kwargs, future = command
            try:
                result = await loop.run_in_executor(
                    self._writer_executor, lambda: getattr(self, operation)(*args, **kwargs)
                )
                if not future.cancelled():
                    future.set_result(result)
            except Exception as exc:
                if not future.cancelled():
                    future.set_exception(exc)
            finally:
                self._write_queue.task_done()

    async def stop_writer(self):
        task = getattr(self, "_write_task", None)
        queue = getattr(self, "_write_queue", None)
        if task and not task.done() and queue is not None:
            await queue.join()
            await queue.put(None)
            await task
        self._write_task = None
        self._write_queue = None

    def update_item(self, item):
        payload = json.dumps(item, separators=(",", ":"), ensure_ascii=False)
        with self._lock:
            self.db.execute(
                "UPDATE seen SET payload = ? WHERE item_id = ?",
                (payload, item["id"]),
            )
            self.db.commit()

    def latest_items(self, limit=50):
        limit = max(0, min(int(limit), 1000))
        with self._lock:
            rows = self.db.execute(
                """SELECT payload FROM seen
                   WHERE payload IS NOT NULL
                   ORDER BY detected DESC LIMIT ?""",
                (limit,),
            ).fetchall()
        items = []
        for row in rows:
            try:
                items.append(json.loads(row[0]))
            except (TypeError, json.JSONDecodeError):
                # One corrupt historical row must not break the entire feed.
                continue
        return items

    def latest_release_items(self, limit=500):
        """Return bounded, persisted release-metric stories for calendar reconciliation."""
        limit = max(0, min(int(limit), 1000))
        with self._lock:
            rows = self.db.execute(
                """SELECT payload FROM seen
                   WHERE payload IS NOT NULL AND payload LIKE '%"release_metrics"%'
                   ORDER BY detected DESC LIMIT ?""",
                (limit,),
            ).fetchall()
        items = []
        for row in rows:
            try:
                item = json.loads(row[0])
                if isinstance(item.get("release_metrics"), dict):
                    items.append(item)
            except (TypeError, json.JSONDecodeError):
                continue
        return items

    def save_calendar_event(self, event):
        """Persist schedule events outside the bounded live SSE replay buffer."""
        event_id = str(event.get("id") or "").strip()
        starts_at = str(event.get("starts_at") or "").strip()
        if not event_id or not starts_at:
            return
        payload = json.dumps(event, separators=(",", ":"), ensure_ascii=False)
        updated_at = datetime.now(timezone.utc).isoformat()
        with self._lock:
            self.db.execute(
                """INSERT INTO calendar_events (event_id, starts_at, payload, updated_at)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(event_id) DO UPDATE SET
                     starts_at = excluded.starts_at,
                     payload = excluded.payload,
                     updated_at = excluded.updated_at""",
                (event_id, starts_at, payload, updated_at),
            )
            self.db.commit()

    def delete_calendar_event(self, event_id):
        with self._lock:
            self.db.execute("DELETE FROM calendar_events WHERE event_id = ?", (str(event_id),))
            self.db.commit()

    def latest_calendar_events(self, limit=5000):
        limit = max(0, min(int(limit), 20000))
        with self._lock:
            rows = self.db.execute(
                "SELECT payload FROM calendar_events ORDER BY starts_at ASC LIMIT ?",
                (limit,),
            ).fetchall()
        events = []
        for row in rows:
            try:
                event = json.loads(row[0])
                if isinstance(event, dict) and event.get("id"):
                    events.append(event)
            except (TypeError, json.JSONDecodeError):
                continue
        return events

    def enqueue_telegram_alert(self, alert_id, message):
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            cursor = self.db.execute(
                """INSERT OR IGNORE INTO telegram_outbox
                   (alert_id, message, status, attempts, next_attempt_at, created_at)
                   VALUES (?, ?, 'pending', 0, ?, ?)""",
                (str(alert_id), str(message), now, now),
            )
            self.db.commit()
            return cursor.rowcount == 1

    def expire_stale_telegram_alerts(self, max_age_minutes=10):
        cutoff = datetime.fromtimestamp(datetime.now(timezone.utc).timestamp() - max(1, int(max_age_minutes)) * 60, timezone.utc).isoformat()
        with self._lock:
            cursor = self.db.execute(
                """UPDATE telegram_outbox SET status='expired',
                   last_error='Expired before delivery; older than the 10-minute alert window'
                   WHERE status='pending' AND created_at < ?""",
                (cutoff,),
            )
            self.db.commit()
            return cursor.rowcount

    def claim_telegram_alert(self, alert_id):
        with self._lock:
            cursor = self.db.execute("UPDATE telegram_outbox SET status='sending' WHERE alert_id=? AND status='pending'", (str(alert_id),))
            self.db.commit()
            return cursor.rowcount == 1

    def mark_telegram_alert_unknown(self, alert_id, reason):
        with self._lock:
            cursor = self.db.execute("UPDATE telegram_outbox SET status='unknown',last_error=? WHERE alert_id=? AND status='sending'", (str(reason)[:500], str(alert_id)))
            self.db.commit()
            return cursor.rowcount

    def mark_telegram_alert_filtered(self, alert_id, reason):
        with self._lock:
            cursor = self.db.execute("UPDATE telegram_outbox SET status='filtered',last_error=? WHERE alert_id=? AND status='pending'", (str(reason)[:500], str(alert_id)))
            self.db.commit()
            return cursor.rowcount

    def recover_inflight_telegram_alerts(self, boot_at=None):
        with self._lock:
            cursor = self.db.execute("""UPDATE telegram_outbox SET status='unknown',
                last_error='Pre-restart Telegram alert quarantined to prevent duplicate delivery'
                WHERE status='sending' OR (status='pending' AND ? IS NOT NULL AND created_at < ?)""",
                (boot_at, boot_at))
            self.db.commit()
            return cursor.rowcount

    def recent_telegram_sent_count(self):
        cutoff = datetime.fromtimestamp(datetime.now(timezone.utc).timestamp() - 3600, timezone.utc).isoformat()
        with self._lock:
            rows = self.db.execute("""SELECT o.sent_at,s.payload FROM telegram_outbox o
                LEFT JOIN seen s ON s.item_id=o.alert_id
                WHERE o.status='sent' AND o.sent_at >= ?""", (cutoff,)).fetchall()
        count = 0
        for _sent_at, payload in rows:
            try:
                item = json.loads(payload) if payload else {}
            except (TypeError, ValueError):
                item = {}
            if not (item.get("telegram_alert_policy") or {}).get("official_release"):
                count += 1
        return count

    def pending_telegram_alerts(self, limit=25):
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            rows = self.db.execute(
                """SELECT o.alert_id,o.message,o.attempts,s.payload FROM telegram_outbox o
                   LEFT JOIN seen s ON s.item_id=o.alert_id
                   WHERE o.status='pending' AND o.next_attempt_at <= ?
                   ORDER BY o.created_at ASC LIMIT ?""",
                (now, max(1, min(int(limit), 100))),
            ).fetchall()
        return [{"alert_id": row[0], "message": row[1], "attempts": int(row[2]),
                 "item": json.loads(row[3]) if row[3] else None} for row in rows]

    def retry_telegram_alert(self, alert_id, error, delay_seconds):
        now = datetime.now(timezone.utc)
        next_attempt = (now.timestamp() + max(1, int(delay_seconds)))
        next_at = datetime.fromtimestamp(next_attempt, timezone.utc).isoformat()
        with self._lock:
            self.db.execute(
                """UPDATE telegram_outbox SET status='pending',attempts = attempts + 1,
                   next_attempt_at = ?, last_error = ?
                   WHERE alert_id = ? AND status IN ('pending','sending')""",
                (next_at, str(error)[:500], str(alert_id)),
            )
            self.db.commit()

    def mark_telegram_alert_sent(self, alert_id):
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            self.db.execute(
                """UPDATE telegram_outbox SET status = 'sent', sent_at = ?, last_error = NULL
                   WHERE alert_id = ? AND status = 'sending'""",
                (now, str(alert_id)),
            )
            row = self.db.execute("SELECT payload FROM seen WHERE item_id = ?", (str(alert_id),)).fetchone()
            if row and row[0]:
                try:
                    item = json.loads(row[0])
                    item.setdefault("timestamps", {})["delivered"] = now
                    self.db.execute("UPDATE seen SET payload = ? WHERE item_id = ?",
                                    (json.dumps(item, separators=(",", ":"), ensure_ascii=False), str(alert_id)))
                except (TypeError, json.JSONDecodeError):
                    pass
            self.db.commit()

    def source_headers(self, source):
        with self._lock:
            row = self.db.execute(
                "SELECT etag, modified FROM source_state WHERE source = ?",
                (source,),
            ).fetchone()
        if not row:
            return {}
        return {
            key: value
            for key, value in (("If-None-Match", row[0]), ("If-Modified-Since", row[1]))
            if value
        }

    def update_source(self, source, etag=None, modified=None, error=None, success=False):
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            self.db.execute(
                """INSERT INTO source_state
                   (source, etag, modified, last_checked, last_success, last_error)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(source) DO UPDATE SET
                     etag = COALESCE(excluded.etag, source_state.etag),
                     modified = COALESCE(excluded.modified, source_state.modified),
                     last_checked = excluded.last_checked,
                     last_success = CASE WHEN ? THEN excluded.last_success
                                         ELSE source_state.last_success END,
                     last_error = excluded.last_error""",
                (
                    source, etag, modified, now, now if success else None,
                    error, int(success),
                ),
            )
            self.db.commit()

    def close(self):
        with self._lock:
            self.db.close()
        executor = getattr(self, "_writer_executor", None)
        if executor is not None:
            executor.shutdown(wait=True)
            self._writer_executor = None


async def write_store(store, operation, *args, **kwargs):
    """Use the production writer queue, while remaining compatible with simple test stores."""
    writer = getattr(store, "write", None)
    if callable(writer):
        return await writer(operation, *args, **kwargs)
    result = getattr(store, operation)(*args, **kwargs)
    if inspect.isawaitable(result):
        return await result
    return result
