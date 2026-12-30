# Dunst Explorer

**Missed a notification? Find it again.** Dunst Explorer is a searchable terminal inbox for Linux desktops running [dunst](https://dunst-project.org/).

You caught the project name before the pop-up disappeared. Was it a Slack message, a question from Claude Code, or a finished Codex task? Search across apps and read the full notification alongside the results.

![Searching for Atlas across all notifications finds a question from Claude Code and a review from Codex](imgs/search.gif)

Press `1` for **All notifications**, type `/atlas`, and press `Enter`. Use `n` to jump to the next match. Search checks both the summary and the message body.

To focus on one app, select its group first. You can also [group alerts across apps and filter out noise with Python](#customize-your-inbox).

[View a static screenshot](screenshot.png)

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
| `1`–`8` | Jump to that row in the group list, counting from the top. `1` is **All notifications**, which is always first and selected at launch. |
| `0` | Same as `1`. |
| `9` | Jump to the last group, wherever it appears in the list. |
| `Alt+↑` / `Alt+↓` | Switch to the previous or next group. |
| `↑` / `↓` or `k` / `j` | Move through alerts and preview the highlighted message. |
| `Page Up` / `Page Down` | Move one page at a time through the alert list. |
| `Home` / `End` | Jump to the first or last alert in the group. |
| `Shift+↑`, `Shift+↓`, `Shift+Page Up`, `Shift+Page Down`, `Shift+Home`, `Shift+End` | Select a range of alerts. |
| `d`, `Delete`, or `Backspace` | Delete the highlighted alert or selected range from the explorer. |
| `c` | Clear the current group. On **All notifications**, clear everything after you confirm with `y` or `Enter`. |
| `/` | Search summaries and message bodies in the current group. Select **All notifications** first to search everything. Press `Enter` to submit or `Esc` to close the search box. |
| `n` | Jump to the next search match. |
| `r` | Refresh history and reload your Python rules. |
| `F4` | Edit your Python rules in `$EDITOR`, then reload them. |
| `q` | Quit. |

## Customize your inbox

By default, each app gets its own group. This rule puts Claude Code and Codex in **Coding agents** and skips reminders from Break Timer. Use the names shown in the **App** field on your desktop.

![Reloading Python rules combines Claude Code and Codex in one group and removes two break reminders from the inbox](imgs/rules.gif)

Press `F4` to edit `custom_rule`. If you have no rules file yet, the explorer creates one from [rules.example.py](rules.example.py).

```python
def custom_rule(n):
    if n.appname == "Break Timer":
        return None
    if n.appname in {"Claude Code", "Codex"}:
        n.group_name = "Coding agents"
    return n
```

Set `group_name` to choose a group, or leave it empty to group by app. Set `use_merged_summary` to show the summary and body together in the list. Return `None` to skip an alert.

The explorer looks for rules in this order.

1. The file specified by `DUNST_TAP_RULES`, if set.
2. `rules.py` in the current working directory.
3. `~/.config/dunst-tap/rules.py`.

`F4` opens whichever file is in effect. If none exists, it creates `~/.config/dunst-tap/rules.py`, or the file named by `DUNST_TAP_RULES` if that is set.

Rules reload when you close the editor. If you edit the file elsewhere, press `r` to reload. If the file has an error, the explorer shows it and keeps using the previous rules.
