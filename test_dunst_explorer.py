"""Drives the real TUI headlessly against a temporary database and rules file."""

import asyncio
from contextlib import nullcontext
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from textual.widgets._footer import FooterKey

import dunst_explorer
import notification_service
import rule_loader
from dunst_common import Notification
from dunst_explorer import ConfirmClearAllScreen, DunstExplorer
from notification_db import NotificationDB
from notification_service import ALL_GROUP

START = datetime(2026, 1, 1, 12, 0)
# Interleaved in time, so "newest first" in All differs from group order.
# One app is named like the All row to prove the two are not confused.
APPS = ["beta", "alpha", "All notifications", "alpha", "beta"]

GROUP_BY_BODY = """
def custom_rule(n):
    n.group_name = "edited"
    return n
"""


@pytest.fixture
def db(tmp_path, monkeypatch) -> NotificationDB:
    database = NotificationDB(tmp_path / "test.db")
    for i, app in enumerate(APPS):
        database.insert(
            Notification(
                id=0,
                appname=app,
                summary=f"summary {i}",
                body=f"needle{i}",
                timestamp=START + timedelta(minutes=i),
                urgency=1,
                dunst_id=i,
                timestamp_mono=i,
            )
        )
    monkeypatch.setattr(dunst_explorer, "NotificationDB", lambda: database)
    monkeypatch.setattr(notification_service, "fetch_dunst_history", list)
    monkeypatch.setattr(rule_loader, "DEFAULT_RULES_PATH", tmp_path / "config" / "rules.py")
    monkeypatch.setattr(DunstExplorer, "suspend", lambda _self: nullcontext())
    monkeypatch.delenv("DUNST_TAP_RULES", raising=False)
    (tmp_path / "cwd").mkdir()
    monkeypatch.chdir(tmp_path / "cwd")
    return database


def drive(scenario) -> None:
    """Run `scenario(app, press)` against a mounted app."""

    async def main() -> None:
        app = DunstExplorer()
        async with app.run_test(size=(160, 40)) as pilot:

            async def press(*keys: str) -> None:
                await pilot.press(*keys)
                await pilot.pause(0.2)

            await pilot.pause(0.3)
            await scenario(app, press)

    asyncio.run(main())


def rows(app: DunstExplorer) -> list[str]:
    return [str(item.query_one("Static").render()) for item in app.category_list.children]


def footer(app: DunstExplorer) -> list[str]:
    keys = [k for k in app.screen.query(FooterKey) if not k.has_class("-command-palette")]
    return [k.description for k in keys]


def bodies(app: DunstExplorer) -> list[str]:
    return [n.body for n in app.notification_list.notifications]


def set_editor(monkeypatch, tmp_path: Path, new_content: str | None) -> Path:
    """Point $EDITOR (with an argument) at a script; returns the log of files it opened."""
    opened, content = tmp_path / "opened.txt", tmp_path / "content.py"
    script = tmp_path / "editor.sh"
    copy = ""
    if new_content is not None:
        content.write_text(new_content)
        copy = f'cp "{content}" "$2"\n'
    script.write_text(f'#!/bin/sh\n[ "$1" = --wait ] || exit 9\necho "$2" >> "{opened}"\n{copy}')
    script.chmod(0o755)
    monkeypatch.setenv("EDITOR", f"{script} --wait")
    return opened


def test_all_group_is_first_and_selected_at_launch(db):
    async def scenario(app, press):
        assert rows(app) == [
            "All notifications (5)",
            "All notifications (1)",
            "alpha (2)",
            "beta (2)",
        ]
        assert app.current_group is ALL_GROUP
        assert app.category_list.index == 0
        assert bodies(app) == ["needle4", "needle3", "needle2", "needle1", "needle0"]

    drive(scenario)


def test_digit_keys(db):
    async def scenario(app, press):
        for key, group in [
            ("3", "alpha"),
            ("1", ALL_GROUP),
            ("2", "All notifications"),
            ("0", ALL_GROUP),
        ]:
            await press(key)
            assert app.current_group == group
        await press("9")
        assert app.current_group == "beta"
        await press("8")  # no such row
        assert app.current_group == "beta"

    drive(scenario)


def test_search_covers_every_group(db):
    async def scenario(app, press):
        for needle in ("needle0", "needle1"):
            await press("slash", *needle, "enter")
            assert app.notification_list.get_selected_notification().body == needle

    drive(scenario)


def test_delete_in_all_updates_group_counts(db):
    async def scenario(app, press):
        await press("shift+down", "d")  # the two newest: beta, alpha
        assert rows(app)[0] == "All notifications (3)"
        assert rows(app)[2:] == ["alpha (1)", "beta (1)"]
        assert bodies(app) == ["needle2", "needle1", "needle0"]
        assert app.current_group is ALL_GROUP

    drive(scenario)


@pytest.mark.parametrize("group_key", ["0", "9"])
def test_cursor_stays_in_place_after_delete(db, group_key):
    for i in range(10, 16):
        db.insert(
            Notification(
                id=0,
                appname="zeta",
                summary="",
                body=f"z{i}",
                timestamp=START + timedelta(minutes=i),
                urgency=1,
                dunst_id=i,
                timestamp_mono=i,
            )
        )

    async def scenario(app, press):
        await press(group_key, "down", "down")
        await press("d")
        assert app.notification_list.get_selected_notification().body == "z12"
        await press("d")
        assert bodies(app)[:4] == ["z15", "z14", "z11", "z10"]
        assert app.notification_list.get_selected_notification().body == "z11"

    drive(scenario)


def test_selected_group_survives_refresh(db):
    async def scenario(app, press):
        await press("9")
        db.mark_deleted(2)  # an alpha row, so counts change and the pane is rebuilt
        await press("r")
        assert rows(app)[2:] == ["alpha (1)", "beta (2)"]
        assert app.current_group == "beta"
        assert app.category_list.get_highlighted_group_name() == "beta"

    drive(scenario)


def add_alert(db: NotificationDB, app_name: str, n: int) -> None:
    db.insert(
        Notification(
            id=0,
            appname=app_name,
            summary="",
            body=f"added{n}",
            timestamp=START + timedelta(minutes=n),
            urgency=1,
            dunst_id=n,
            timestamp_mono=n,
        )
    )


def lit_rows(pane) -> list[int]:
    return [i for i, item in enumerate(pane.children) if item.highlighted]


def test_one_group_lit_when_new_group_appears_above(db):
    async def scenario(app, press):
        await press("9", "d")
        add_alert(db, "aaa", 20)
        await press("r")
        assert rows(app)[-1] == "beta (1)"
        assert app.current_group == "beta"
        assert lit_rows(app.category_list) == [len(rows(app)) - 1]

    drive(scenario)


def test_one_alert_lit_when_new_alert_appears_above(db):
    async def scenario(app, press):
        await press("9", "end")
        add_alert(db, "beta", 20)
        await press("r")
        assert bodies(app) == ["added20", "needle4", "needle0"]
        assert lit_rows(app.notification_list) == [2]

    drive(scenario)


def test_clear_label_follows_selection(db):
    async def scenario(app, press):
        def label():
            return [d for d in footer(app) if d.startswith("Clear")]

        assert label() == ["Clear All"]
        await press("2")
        assert label() == ["Clear Group"]
        await press("0")
        assert label() == ["Clear All"]
        await press("alt+down")
        assert label() == ["Clear Group"]
        await press("alt+up")
        assert label() == ["Clear All"]

    drive(scenario)


@pytest.mark.parametrize("confirm", ["y", "enter"])
def test_clear_all_asks_first(db, confirm):
    async def scenario(app, press):
        for cancel in ("n", "escape"):
            await press("c")
            assert isinstance(app.screen, ConfirmClearAllScreen)
            await press(cancel)
            assert len(db.get_all_notifications()) == 5
        await press("c", confirm)
        assert db.get_all_notifications() == []
        assert rows(app) == ["All notifications (0)"]

    drive(scenario)


def test_clear_group_is_instant_and_scoped(db):
    async def scenario(app, press):
        await press("3", "c")
        assert rows(app) == ["All notifications (3)", "All notifications (1)", "beta (2)"]

    drive(scenario)


@pytest.mark.parametrize(
    ("group_key", "expected_row", "expected_group", "expected_bodies"),
    [
        ("3", 2, "beta", ["needle4", "needle0"]),  # the next group moves up into the row
        ("9", 2, "alpha", ["needle3", "needle1"]),  # last group: fall back to the new last one
    ],
)
def test_group_cursor_stays_in_place_after_clear_group(
    db, group_key, expected_row, expected_group, expected_bodies
):
    async def scenario(app, press):
        await press(group_key, "c")
        assert app.category_list.index == expected_row
        assert lit_rows(app.category_list) == [expected_row]
        assert app.current_group == expected_group
        assert bodies(app) == expected_bodies

    drive(scenario)


def test_clearing_every_group_ends_at_all(db):
    async def scenario(app, press):
        await press("9")
        for _ in range(3):
            await press("c")
        assert rows(app) == ["All notifications (0)"]
        assert app.current_group is ALL_GROUP
        assert lit_rows(app.category_list) == [0]

    drive(scenario)


def test_f4_creates_edits_and_reloads(db, tmp_path, monkeypatch):
    opened = set_editor(monkeypatch, tmp_path, GROUP_BY_BODY)
    created = []
    monkeypatch.setattr(
        dunst_explorer,
        "create_rules_file",
        lambda p: (rule_loader.create_rules_file(p), created.append(p.read_text())),
    )

    async def scenario(app, press):
        assert footer(app)[-1] == "Edit Rules"
        await press("f4")
        path = tmp_path / "config" / "rules.py"
        assert opened.read_text().split() == [str(path)]
        assert created == [rule_loader.TEMPLATE_PATH.read_text()]
        assert rows(app) == ["All notifications (5)", "edited (5)"]

    drive(scenario)


@pytest.mark.parametrize(
    "broken", ["def (", "import no_such_module_x", "x = 1  # no custom_rule", "raise SystemExit"]
)
def test_broken_rules_keep_previous(db, tmp_path, monkeypatch, broken):
    rules = tmp_path / "cwd" / "rules.py"
    rules.write_text(GROUP_BY_BODY)
    set_editor(monkeypatch, tmp_path, broken)

    async def scenario(app, press):
        for key in ("f4", "r"):
            app.clear_notifications()
            await press(key)
            assert rules.read_text() == broken
            assert rows(app) == ["All notifications (5)", "edited (5)"]
            assert [n.severity for n in app._notifications] == ["error"]

    drive(scenario)


@pytest.mark.parametrize("editor", [None, "", "no-such-editor-x"])
def test_f4_without_usable_editor(db, tmp_path, monkeypatch, editor):
    if editor is None:
        monkeypatch.delenv("EDITOR", raising=False)
    else:
        monkeypatch.setenv("EDITOR", editor)

    async def scenario(app, press):
        await press("f4")
        assert [n.severity for n in app._notifications] == ["error"]
        assert not (tmp_path / "config").exists()

    drive(scenario)
