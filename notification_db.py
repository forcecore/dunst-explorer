#!/usr/bin/env python3
"""
notification_db.py - SQLite database for notification persistence.

Handles storage and retrieval of dunst notifications.
"""

import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from textual import log

from dunst_common import Notification

# =============================================================================
# Configuration
# =============================================================================

DB_DIR = Path.home() / ".local" / "share" / "dunst-tap"
DB_PATH = DB_DIR / "notifications.db"
CLEANUP_DAYS = 3
CLEANUP_INTERVAL_SECONDS = 3600  # Run cleanup every hour

# `id` is a surrogate key owned by SQLite. dunst's own id restarts from 1 on
# every daemon restart, so it is only unique when paired with timestamp_mono
# (microseconds since boot), which is what the UNIQUE constraint enforces.
SCHEMA_SQL = """
    CREATE TABLE notifications (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        dunst_id INTEGER,
        appname TEXT,
        summary TEXT,
        body TEXT,
        timestamp_mono INTEGER,
        timestamp_wall TEXT,
        urgency INTEGER,
        category TEXT,
        deleted INTEGER DEFAULT 0,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(dunst_id, timestamp_mono)
    )
"""


# =============================================================================
# Database
# =============================================================================


class NotificationDB:
    """SQLite database for notification state persistence."""

    def __init__(self, db_path: Path = DB_PATH):
        self.db_path = db_path
        self._last_cleanup_time = 0.0
        self._ensure_dir()
        self._init_db()

    def _ensure_dir(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        log.info(f"Database path: {self.db_path}")

    @contextmanager
    def _connection(self):
        """Context manager for database connections."""
        conn = sqlite3.connect(self.db_path)
        try:
            yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='notifications'"
            )
            if cursor.fetchone() is None:
                cursor.execute(SCHEMA_SQL)
            else:
                columns = {row[1] for row in cursor.execute("PRAGMA table_info(notifications)")}
                if "dunst_id" not in columns:
                    self._migrate_legacy_ids(cursor)
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_deleted ON notifications(deleted)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_created ON notifications(created_at)")
            conn.commit()
        self._cleanup_old()

    def _migrate_legacy_ids(self, cursor: sqlite3.Cursor) -> None:
        """Rebuild the table so the primary key no longer is dunst's notification id.

        The original schema used dunst's id as the primary key. That counter
        restarts from 1 whenever the dunst daemon restarts, so after a restart
        every new notification collided with an old row and was silently
        dropped. Existing rows are preserved with their id moved to dunst_id.
        """
        cursor.execute("ALTER TABLE notifications RENAME TO notifications_legacy")
        cursor.execute(SCHEMA_SQL)
        cursor.execute("""
            INSERT INTO notifications
                (dunst_id, appname, summary, body, timestamp_mono, timestamp_wall,
                 urgency, category, deleted, created_at)
            SELECT id, appname, summary, body, timestamp_mono, timestamp_wall,
                   urgency, category, deleted, created_at
            FROM notifications_legacy
        """)
        migrated = cursor.rowcount
        # Dropping the old table also drops the indexes that followed the rename.
        cursor.execute("DROP TABLE notifications_legacy")
        log.info(f"Migrated {migrated} rows to the dunst_id schema in {self.db_path}")

    def _cleanup_old(self) -> None:
        """Delete notifications older than CLEANUP_DAYS."""
        with self._connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "DELETE FROM notifications WHERE created_at < datetime('now', ?)",
                (f"-{CLEANUP_DAYS} days",),
            )
            deleted_count = cursor.rowcount
            conn.commit()
        if deleted_count > 0:
            log.info(f"Cleaned up {deleted_count} old notifications")
        self._last_cleanup_time = time.time()

    def _maybe_cleanup(self) -> None:
        """Run cleanup if enough time has passed since last cleanup."""
        if time.time() - self._last_cleanup_time >= CLEANUP_INTERVAL_SECONDS:
            self._cleanup_old()

    def exists(self, notif: Notification) -> bool:
        """True if this notification is already stored, deleted rows included."""
        with self._connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT 1 FROM notifications WHERE dunst_id = ? AND timestamp_mono = ?",
                notif.dedup_key,
            )
            return cursor.fetchone() is not None

    def insert(self, notif: Notification) -> int | None:
        """Insert notification if not already stored. Returns its row id, or None."""
        with self._connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT OR IGNORE INTO notifications
                (dunst_id, appname, summary, body, timestamp_mono, timestamp_wall,
                 urgency, category)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    notif.dunst_id,
                    notif.appname,
                    notif.summary,
                    notif.body,
                    notif.timestamp_mono,
                    notif.timestamp.isoformat(),
                    notif.urgency,
                    notif.category,
                ),
            )
            if cursor.rowcount == 0:
                return None
            row_id = cursor.lastrowid
            conn.commit()
        self._maybe_cleanup()
        return row_id

    def mark_deleted(self, notif_id: int) -> None:
        """Soft delete a notification."""
        with self._connection() as conn:
            cursor = conn.cursor()
            cursor.execute("UPDATE notifications SET deleted = 1 WHERE id = ?", (notif_id,))
            conn.commit()

    def mark_deleted_bulk(self, notif_ids: list[int]) -> int:
        """Soft delete multiple notifications by ID. Returns count."""
        if not notif_ids:
            return 0
        with self._connection() as conn:
            cursor = conn.cursor()
            placeholders = ",".join("?" * len(notif_ids))
            cursor.execute(
                f"UPDATE notifications SET deleted = 1 WHERE id IN ({placeholders}) AND deleted = 0",
                notif_ids,
            )
            count = cursor.rowcount
            conn.commit()
            return count

    def mark_all_deleted(self) -> int:
        """Soft delete all notifications. Returns count."""
        with self._connection() as conn:
            cursor = conn.cursor()
            cursor.execute("UPDATE notifications SET deleted = 1 WHERE deleted = 0")
            count = cursor.rowcount
            conn.commit()
            return count

    def get_all_notifications(self) -> list[Notification]:
        """Get all active notifications."""
        with self._connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT id, dunst_id, appname, summary, body, timestamp_mono,
                       timestamp_wall, urgency, category
                FROM notifications
                WHERE deleted = 0
                ORDER BY timestamp_wall DESC
                """
            )
            return [Notification.from_db_row(row) for row in cursor.fetchall()]
