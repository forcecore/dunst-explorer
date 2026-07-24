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
    """A dunst notification."""

    id: int
    appname: str
    summary: str
    body: str
    timestamp: datetime
    urgency: int  # 0=LOW, 1=NORMAL, 2=CRITICAL
    timestamp_mono: int = 0
    category: str = ""
    group_name: str = ""
    use_merged_summary: bool = False

    @classmethod
    def from_dunst_dict(cls, raw: dict, group_name: str = "") -> "Notification":
        """Parse a notification from dunst JSON format."""
        timestamp_mono = glom(raw, "timestamp.data")
        return cls(
            id=glom(raw, "id.data"),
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
            appname=row[1],
            summary=row[2],
            body=row[3],
            timestamp_mono=row[4],
            timestamp=datetime.fromisoformat(row[5]),
            urgency=row[6],
            category=row[7],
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
