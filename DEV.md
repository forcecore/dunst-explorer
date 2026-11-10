# Dunst Notification Monitor - Developer Notes

## Overview
Two Python scripts for monitoring dunst notifications in a byobu session:
1. **dunst_logger.py** - Simple logger that outputs new notifications using logzero
2. **dunst_explorer.py** - Textual TUI with 3-pane grouped exploration

## Project Structure

| File | Purpose |
|------|---------|
| `dunst_common.py` | Shared utilities: `Notification` dataclass, `fetch_dunst_history()`, timestamp conversion |
| `dunst_logger.py` | Script 1: Polling logger |
| `dunst_explorer.py` | Script 2: Textual TUI explorer |
| `requirements.txt` | Dependencies |

**Runtime data:** `~/.local/share/dunst-tap/notifications.db` (SQLite, auto-created)

## Key Technical Details

### Dunst History Access
- Command: `dunstctl history` returns JSON
- Structure: `{"type": "aa{sv}", "data": [[{field: {type, data}, ...}]]}`
- Timestamp is **microseconds since boot** (monotonic), requires conversion to wall-clock

### Timestamp Conversion (in dunst_common.py)
```python
def get_boot_time() -> datetime:
    uptime_seconds = float(Path("/proc/uptime").read_text().split()[0])
    return datetime.now() - timedelta(seconds=uptime_seconds)


def monotonic_to_wallclock(timestamp_us: int) -> datetime:
    return get_boot_time() + timedelta(microseconds=timestamp_us)
```

### Notification Dataclass (in dunst_common.py)
```python
@dataclass
class Notification:
    id: int
    appname: str
    summary: str
    body: str
    timestamp: datetime
    urgency: int  # 0=LOW, 1=NORMAL, 2=CRITICAL
    timestamp_mono: int = 0
    category: str = ""
    group_name: str = ""
```

Factory methods:
- `from_dunst_dict(raw, group_name)` - Parse from dunst JSON
- `from_db_row(row)` - Create from SQLite row

---

## Script 1: dunst_logger.py

### Behavior
- Poll `dunstctl history` every 2 seconds
- Track seen notification IDs to log only NEW ones
- Human-readable output via logzero

### Output Format
```
[I 2026-01-28 11:53:23] [*] [2026-01-28 11:53:23] Slack: New message in #general
[D 2026-01-28 11:53:23]     Body: @john mentioned you...
[I 2026-01-28 11:55:30] [!] [2026-01-28 11:55:30] System: Battery low!
```
- `[-]` LOW, `[*]` NORMAL, `[!]` CRITICAL

### Memory Management
- Track seen IDs in a set
- Prune when > 10,000 IDs (keep only current batch)

---

## Script 2: dunst_explorer.py

### TUI Layout (Textual) - 3-Column Design
```
+------------------+---------------------------+--------------------------+
| Categories       | Notifications             | Details                  |
| ----------------| -------------------------| ------------------------|
| > Slack (45)     | > [11:53] #server-status  | App:     Slack           |
|   Firefox (32)   |   [11:52] #general        | Summary: [factec-trading]|
|   Discord (8)    |   [11:50] @john.doe       | Time:    11:53:23        |
|   System (12)    |   [11:48] New message     | Urgency: NORMAL          |
|   [Unknown] (30) |   [11:45] Reminder        | ------------------------|
|                  |                           | Body:                    |
|                  |                           | Project: greylake        |
|                  |                           | Server: genesis          |
|                  |                           | Event: CPU > 90%         |
+------------------+---------------------------+--------------------------+
| [Q]uit  [R]efresh  [D]elete  [C]lear all                               |
+------------------------------------------------------------------------+
```

### Navigation
- `h`/`left` - Move focus to left pane
- `l`/`right` - Move focus to right pane
- `j`/`down` - Move selection down in current pane
- `k`/`up` - Move selection up in current pane
- `Enter` - Select item and move to next pane
- `d`/`Delete` - Delete selected notification (soft delete)
- `c` - Clear all (delete all in current group, or all if no group selected)
- `r` - Manual refresh
- `q`/`Escape` - Quit

### Grouping Logic (Two-Tier)

**Tier 1: Custom Regex Rules** (user-defined in CUSTOM_RULES, checked first)
```python
CUSTOM_RULES: list[GroupingRule] = [
    # Examples:
    # GroupingRule(name="Server Alerts", field="summary", pattern=re.compile(r"(cpu|memory|disk|server)", re.I)),
    # GroupingRule(name="Build Failures", field="body", pattern=re.compile(r"(build failed|test failed)", re.I)),
]
```

**Tier 2: Auto-group by App Name** (for notifications not matching custom rules)
- If no custom rule matches, group by `appname` field
- Falls back to `[Unknown]` if appname is empty

### Widget Classes
- `CategoryList(ListView)` - Left pane showing groups with counts
- `NotificationList(ListView)` - Middle pane showing notifications in selected group
- `DetailPanel(Static)` - Right pane showing full notification details

### State Management (SQLite)

**Database:** `~/.local/share/dunst-tap/notifications.db`

**Schema:**
```sql
CREATE TABLE notifications (
    id INTEGER PRIMARY KEY,          -- dunst notification ID
    appname TEXT,
    summary TEXT,
    body TEXT,
    timestamp_mono INTEGER,          -- original monotonic timestamp
    timestamp_wall TEXT,             -- wall-clock ISO timestamp
    urgency INTEGER,
    category TEXT,
    group_name TEXT,                 -- computed group (custom rule or appname)
    deleted INTEGER DEFAULT 0,       -- soft delete flag
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_deleted ON notifications(deleted);
CREATE INDEX idx_group ON notifications(group_name);
CREATE INDEX idx_created ON notifications(created_at);
```

**Cleanup:** On startup, deletes rows where `created_at < datetime('now', '-3 days')`

**Unread limit:** Each category retains its 1,000 newest unread notifications. Older
notifications are soft-deleted, so they remain recorded in SQLite and cannot reappear
when `dunstctl history` returns them.

**NotificationDB methods:**
- `insert(notif)` - Insert if ID not exists, returns True if inserted
- `mark_deleted(notif_id)` - Soft delete single notification
- `mark_all_deleted_in_group(group_name)` - Soft delete all in group
- `mark_all_deleted()` - Soft delete all notifications
- `get_groups()` - Get group names with counts of active notifications
- `get_notifications_in_group(group_name)` - Get active notifications in group

### Async Polling
- Background task polls every 60 seconds (configurable via `POLL_INTERVAL_SECONDS`)
- Uses `run_in_executor()` for subprocess to avoid blocking UI
- Updates UI via `call_later()` after fetching

### Configuration Constants
```python
POLL_INTERVAL_SECONDS = 60.0
MAX_NOTIFICATIONS = 1000
DB_DIR = Path.home() / ".local" / "share" / "dunst-tap"
DB_PATH = DB_DIR / "notifications.db"
CLEANUP_DAYS = 3
```

---

## Dependencies (requirements.txt)
```
logzero>=1.7.0
textual>=0.47.0
```

---

## Running

**Logger:**
```bash
python dunst_logger.py
```

**Explorer:**
```bash
python dunst_explorer.py
```

## Testing

1. **Test dunst_logger.py**
   - Run script: `python dunst_logger.py`
   - Send test notification: `notify-send "Test" "Hello world"`
   - Verify it appears in logger output within 2 seconds

2. **Test dunst_explorer.py**
   - Run script: `python dunst_explorer.py`
   - Send multiple test notifications: `notify-send -a "Slack" "Channel" "Message"` etc.
   - Verify 3-pane layout: categories -> notifications -> details
   - Test navigation: h/j/k/l and arrow keys between panes
   - Test Delete key: select notification, press Delete, verify it disappears
   - Verify SQLite DB created at `~/.local/share/dunst-tap/notifications.db`
   - Test persistence: quit and restart, deleted items should stay hidden

## Debugging

You need textual-dev package.
1. `pip install textual-dev`
2. Run `textual console`
3. In another console, run `textual run --dev dunst_explorer.py`
