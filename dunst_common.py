#!/usr/bin/env python3
"""
dunst_common.py - Shared utilities for dunst notification tools.

Contains common data structures and functions used by both dunst_logger and dunst_explorer.
"""

import json
import subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from glom import glom


def get_boot_time() -> datetime:
    """Calculate system boot time from /proc/uptime."""
    uptime_seconds = float(Path("/proc/uptime").read_text().split()[0])
    return datetime.now() - timedelta(seconds=uptime_seconds)


def monotonic_to_wallclock(timestamp_us: int) -> datetime:
    """Convert dunst monotonic timestamp (microseconds) to wall-clock datetime."""
    boot_time = get_boot_time()
    return boot_time + timedelta(microseconds=timestamp_us)


URGENCY_MAP = {
    "LOW": 0,
    "NORMAL": 1,
    "CRITICAL": 2,
}


@dataclass
class Notification:
    """A dunst notification.

    `id` is the database row id and is stable for the lifetime of the row.
    `dunst_id` is dunst's own counter, which restarts from 1 every time the
    dunst daemon restarts, so it is NOT unique over time and must never be used
    alone to identify a notification. Use `dedup_key` for identity instead.
    """

    id: int
    appname: str
    summary: str
    body: str
    timestamp: datetime
    urgency: int  # 0=LOW, 1=NORMAL, 2=CRITICAL
    dunst_id: int = 0
    timestamp_mono: int = 0
    category: str = ""
    group_name: str = ""
    use_merged_summary: bool = False

    @property
    def dedup_key(self) -> tuple[int, int]:
        """Identity of a notification as emitted by dunst.

        timestamp_mono is microseconds since boot, so it is distinct per
        notification and survives a dunst restart (unlike dunst_id).
        """
        return (self.dunst_id, self.timestamp_mono)

    @classmethod
    def from_dunst_dict(cls, raw: dict, group_name: str = "") -> "Notification":
        """Parse a notification from dunst JSON format."""
        timestamp_mono = glom(raw, "timestamp.data")
        return cls(
            id=0,  # assigned by the database on insert
            dunst_id=glom(raw, "id.data"),
            appname=glom(raw, "appname.data"),
            summary=glom(raw, "summary.data"),
            body=glom(raw, "body.data"),
            timestamp_mono=timestamp_mono,
            timestamp=monotonic_to_wallclock(timestamp_mono),
            urgency=URGENCY_MAP.get(glom(raw, "urgency.data", default="NORMAL"), 1),
            category=glom(raw, "category.data", default=""),
            group_name=group_name,
        )

    @classmethod
    def from_db_row(cls, row: tuple) -> "Notification":
        """Create from database row. group_name and use_merged_summary are set by custom rules."""
        return cls(
            id=row[0],
            dunst_id=row[1],
            appname=row[2],
            summary=row[3],
            body=row[4],
            timestamp_mono=row[5],
            timestamp=datetime.fromisoformat(row[6]),
            urgency=row[7],
            category=row[8],
            group_name="",  # Will be set by custom rules
            use_merged_summary=False,  # Will be set by custom rules
        )


def fetch_dunst_history() -> list[Notification]:
    """Fetch and parse dunst notification history."""
    result = subprocess.run(
        ["dunstctl", "history"],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(result.stdout)
    raw_notifications = data["data"][0] if data["data"] else []
    return [Notification.from_dunst_dict(n) for n in raw_notifications]
