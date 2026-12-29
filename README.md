# Dunst Explorer

**An inbox for your Linux desktop notifications.** Catch up on alerts you missed with a three-pane terminal app for [dunst](https://dunst-project.org/). Groups are on the left, recent alerts are in the middle, and the full message is on the right. The menu bar at the bottom shows the main shortcuts while you browse.

![Dunst Explorer showing notification groups, the alert list, message details, and the shortcut bar](screenshot.png)

- **Catch up on missed alerts.** Browse recent notifications, search their contents, and clear them as you go.
- **Organize alerts with Python.** Group by app out of the box, or write a `rules.py` that files alerts by sender, matches message text, or drops routine noise. Use regular expressions and any other Python logic you need.

## Quick start

You'll need a Linux desktop running dunst, `dunstctl` on your `PATH`, and [uv](https://docs.astral.sh/uv/). Python 3.11 and newer should work. Run these commands from your `dunst-explorer` checkout to install the dependencies and start the app.

```sh
uv venv
source .venv/bin/activate
uv pip install -r requirements.txt
python dunst_explorer.py
```

The explorer imports what dunst still has in its history, then checks for updates every minute while idle. It saves imported alerts locally in `~/.local/share/dunst-tap/notifications.db` and purges rows three days after import. Press `r` to refresh immediately.

## Keyboard shortcuts

| Key | Action |
| --- | --- |
| `0` | Jump to **All notifications**, which is always first and selected at launch. |
| `1`–`8` | Jump to one of the first eight groups below **All notifications**. |
| `9` | Jump to the last group, wherever it appears in the list. |
| `Alt+↑` / `Alt+↓` | Switch to the previous or next group. |
| `↑` / `↓` or `k` / `j` | Move through alerts and preview the highlighted message. |
| `Page Up` / `Page Down` | Move one page at a time through the alert list. |
| `Home` / `End` | Jump to the first or last alert in the group. |
| `Shift+↑`, `Shift+↓`, `Shift+Page Up`, `Shift+Page Down`, `Shift+Home`, `Shift+End` | Select a range of alerts. |
| `d`, `Delete`, or `Backspace` | Delete the highlighted alert or selected range from the explorer. |
| `c` | Clear the current group. On **All notifications**, clear everything after you confirm with `y`. |
| `/` | Search summaries and message bodies in the current group. Select **All notifications** first to search everything. Press `Enter` to submit or `Esc` to close the search box. |
| `n` | Jump to the next search match. |
| `r` | Refresh history and reload your Python rules. |
| `F4` | Edit your Python rules in `$EDITOR`, then reload them. |
| `q` | Quit. |

## Customize your inbox

Press `F4` to edit `custom_rule` in your rules file. If you have no rules file yet, the explorer creates one from [rules.example.py](rules.example.py). For example, combine Slack and Telegram alerts into one group and filter out break reminders.

```python
from dunst_common import Notification


def custom_rule(notification: Notification) -> Notification | None:
    if "break time" in notification.summary.casefold():
        return None

    if notification.appname.casefold() in {"slack", "telegram"}:
        notification.group_name = "Messaging"
        notification.use_merged_summary = True

    return notification
```

Set `group_name` to choose a group, or leave it empty to group by app. Set `use_merged_summary` to show the summary and body together in the list. Return `None` to skip an alert.

The explorer looks for rules in this order.

1. The file specified by `DUNST_TAP_RULES`, if set.
2. `rules.py` in the current working directory.
3. `~/.config/dunst-tap/rules.py`.

`F4` opens whichever file is in effect. If none exists, it creates `~/.config/dunst-tap/rules.py`, or the file named by `DUNST_TAP_RULES` if that is set.

Rules reload when you close the editor. If you edit the file elsewhere, press `r` to reload. If the file has an error, the explorer shows it and keeps using the previous rules.
