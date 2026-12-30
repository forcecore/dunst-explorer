# Dunst Explorer

## What This Is

Dunst Explorer is a three-pane terminal inbox for Linux desktop notifications from [dunst](https://dunst-project.org/). The main entry point, `dunst_explorer.py`, uses Textual to show groups, notifications, and message details. `dunst_logger.py` is a standalone polling logger that writes new notifications via logzero.

## Running

```bash
python dunst_explorer.py
```

Debugging the TUI (requires `textual-dev`):
```bash
textual console              # Terminal 1
textual run --dev dunst_explorer.py  # Terminal 2
```

## Linting

```bash
ruff check .    # Line length: 100
ruff format .
```

## Architecture

```
dunst_common.py          Notification dataclass, fetch_dunst_history(), timestamp conversion
                          (monotonic microseconds → wall-clock via /proc/uptime)
         │
         ├── dunst_logger.py         Standalone polling logger (no DB, no TUI)
         │
         ├── notification_db.py      SQLite persistence layer (soft-delete pattern)
         │                           DB at ~/.local/share/dunst-tap/notifications.db
         │
         ├── rule_loader.py          Loads custom_rule() from rules.py
         │                           Search order: $DUNST_TAP_RULES → ./rules.py → ~/.config/dunst-tap/rules.py
         │
         ├── notification_service.py Service layer: fetch → apply rules → store → in-memory caches
         │                           Maintains notis_by_id and notis_by_group dicts
         │
         └── dunst_explorer.py       Textual App with CategoryList, NotificationList, DetailPanel
                                     Async polling (60s), idle-gated auto-refresh
```

### Key Data Flow (TUI)

`dunstctl history` (JSON) → `fetch_dunst_history()` → `NotificationService.fetch_and_store()` skips stored notifications, applies `custom_rule()`, and inserts accepted notifications.

On refresh, `NotificationService.refresh_groups()` reapplies rules to active database rows and rebuilds the caches used by the UI. The explorer checks every 60 seconds and refreshes automatically if there has been no keyboard input for at least 10 seconds.

### Custom Rules System

Users define `custom_rule(notif) → Notification | None` in `rules.py`. The function can:
- Return the notification unchanged (grouped by appname by default)
- Return `None` to discard
- Set `notif.group_name` to override grouping
- Set `notif.use_merged_summary = True` to merge summary+body in the notification list

`rules.example.py` is the template for the user's `rules.py`. Pressing `r` in the TUI reloads rules from disk and refreshes history. `F4` opens the rules file in effect in `$EDITOR` (creating it from the template if missing), then does the same. If a reload fails, the previous rules stay active and the error is shown.

### DB Schema

The `notifications` table uses a SQLite row ID and deduplicates on `(dunst_id, timestamp_mono)` because dunst can reuse IDs after a daemon restart. Soft-deleted rows stay in the database to prevent reimport. Cleanup purges rows three days after import, and the service keeps at most 1,000 active notifications per group. Group membership is computed from stored rows at runtime. "All notifications" (`ALL_GROUP`) is a view over every group, not an entry in `notis_by_group`, so the per-group cap does not apply to it.

### TUI Navigation

Use `Alt+↑` and `Alt+↓` to switch groups, `1`–`8` to jump to that row counting from the top (`1` is "All notifications", always the first row), `0` as an alias of `1`, and `9` to jump to the last group. Use `↑` and `↓` or `k` and `j` to browse alerts. See the [keyboard shortcut table](README.md#keyboard-shortcuts) for search, selection, and deletion controls.

## Dependencies

`glom`, `logzero`, `textual` (see `requirements.txt`). Install with `uv pip install -r requirements.txt`.
