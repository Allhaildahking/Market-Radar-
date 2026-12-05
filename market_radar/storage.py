"""SQLite persistence for news items and conditional source-fetch state."""
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock


class Store:
    """Thread-safe SQLite store with explicit indexes and bounded query helpers."""

    def __init__(self, path):
        database = Path(path)
        database.parent.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self.db = sqlite3.connect(str(database), check_same_thread=False, timeout=15)
        self.db.execute("PRAGMA busy_timeout = 15000")
        self.db.execute("PRAGMA journal_mode = WAL")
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
        self.db.commit()

    def has_seen(self, item_id):
        with self._lock:
            return self.db.execute(
                "SELECT 1 FROM seen WHERE item_id = ?", (item_id,)
            ).fetchone() is not None

    def save_item(self, item):
        payload = json.dumps(item, separators=(",", ":"), ensure_ascii=False)
        with self._lock:
            self.db.execute(
                """INSERT OR IGNORE INTO seen
                   (item_id, source, title, link, published, detected, alert_level, payload)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    item["id"], item["source"], item["title"], item["link"],
                    item.get("published"), item["detected"], item["level"], payload,
                ),
            )
            self.db.commit()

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
