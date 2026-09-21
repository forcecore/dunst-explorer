# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Is

dunst-tap is a Linux desktop notification monitor for [dunst](https://dunst-project.org/). It has two entry points:

1. **`dunst_logger.py`** - Simple polling logger that outputs new notifications via logzero (runs in terminal/byobu)
2. **`dunst_explorer.py`** - Textual TUI with 3-pane layout (categories | notifications | details) for browsing/managing notifications

## Running

```bash
python dunst_logger.py     # Logger mode
python dunst_explorer.py   # TUI explorer mode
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

`dunstctl history` (JSON) → `fetch_dunst_history()` → `NotificationService.fetch_and_store()` applies `custom_rule()` → `NotificationDB.insert()` → in-memory caches → UI refresh

### Custom Rules System

Users define `custom_rule(notif) → Notification | None` in `rules.py`. The function can:
- Return the notification unchanged (grouped by appname by default)
- Return `None` to discard
- Set `notif.group_name` to override grouping
- Set `notif.use_merged_summary = True` to merge summary+body in the notification list

`rules.example.py` is the template; `rules.py` contains the actual user rules. Pressing `r` in the TUI hot-reloads rules from disk.

### DB Schema

Single `notifications` table with soft-delete (`deleted` column). Auto-cleanup of rows older than 3 days. No `group_name` column in DB — grouping is computed at runtime by applying rules to DB rows.

### TUI Navigation

vim-style: `h/l` for pane focus, `j/k` for list navigation, `Enter` to drill in, `d` to delete, `c` to clear group, `/` to search, `n` for next match, `1-8` to jump to category by index, `9` to jump to the last category (browser-tab style).

## Dependencies

`glom`, `logzero`, `textual` (see `requirements.txt`). Install with `uv pip install -r requirements.txt`.
