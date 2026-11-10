#!/usr/bin/env python3
"""
dunst_explorer.py - Textual TUI for exploring dunst notifications.

A 3-pane interface for browsing notifications grouped by custom rules or app name.
"""

import asyncio
import time
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

import logzero
from logzero import logger
from rich.markup import escape as rich_escape
from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.reactive import reactive
from textual.widgets import Footer, Input, ListItem, ListView, Static

from dunst_common import Notification
from notification_db import NotificationDB
from notification_service import NotificationService
from rule_loader import load_custom_rule

LOG_PATH = Path(__file__).resolve().parent / "logs" / "dunst_explorer.log"
LOG_RETENTION_DAYS = 3

# =============================================================================
# Configuration
# =============================================================================

POLL_INTERVAL_SECONDS = 60.0
IDLE_THRESHOLD_SECONDS = 10.0  # Only auto-refresh if user idle for this long
MAX_NOTIFICATIONS = 1000

URGENCY_NAMES = {0: "LOW", 1: "NORMAL", 2: "CRITICAL"}


# =============================================================================
# Helper Functions
# =============================================================================


def remove_spaces(text: str) -> str:
    """Remove excessive spaces and newlines from text."""
    # Normalize all Unicode whitespace to regular space, remove non-printable chars
    x = "".join(" " if c.isspace() else c for c in text if c.isprintable() or c.isspace())
    x = x.replace("\n", " ").replace("\r", " ").replace("\t", " ")
    while "  " in x:
        x = x.replace("  ", " ")
    return x.strip()


def get_notification_display_summary(notif: Notification, max_length: int) -> str:
    """
    Get the display summary for a notification, truncating if needed.

    Args:
        notif: The notification to format
        max_length: Maximum length of the summary before truncation

    Returns:
        Formatted and potentially truncated summary string
    """
    if notif.use_merged_summary:
        parts = [notif.summary.strip(), notif.body.strip()]
        display_summary = " ".join(p for p in parts if p)
    else:
        display_summary = notif.summary
    display_summary = remove_spaces(display_summary)

    if len(display_summary) > max_length:
        return display_summary[:max_length] + "..."
    return display_summary


# =============================================================================
# TUI Widgets
# =============================================================================


class CategoryList(ListView):
    """Left pane: list of notification groups."""

    can_focus = False

    class CategorySelected(Message):
        """Sent when a category is selected (Enter key)."""

        def __init__(self, group_name: str) -> None:
            self.group_name = group_name
            super().__init__()

    class CategoryHighlighted(Message):
        """Sent when a category is highlighted (up/down navigation)."""

        def __init__(self, group_name: str) -> None:
            self.group_name = group_name
            super().__init__()

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.groups: dict[str, int] = {}
        self._update_counter = 0
        self._selected_group: str | None = None

    def update_groups(self, groups: dict[str, int]) -> None:
        """Update the category list with new groups."""
        # Skip re-render only if groups is non-empty and unchanged
        if groups and self.groups == groups:
            return

        # Preserve selection
        self._selected_group = self.get_highlighted_group_name()
        self.groups = groups
        self._update_counter += 1
        counter = self._update_counter

        self.clear()

        if not groups:
            self.append(ListItem(Static("[dim]No notifications yet. Waiting...[/dim]")))
            return

        new_index = 0
        for i, (group_name, count) in enumerate(sorted(groups.items())):
            item = ListItem(Static(Text(f"{group_name} ({count})")), id=f"cat-{counter}-{i}")
            item.group_name = group_name  # type: ignore
            self.append(item)
            if group_name == self._selected_group:
                new_index = i

        self.index = new_index
        self.call_after_refresh(self._restore_highlight, new_index)

    def _restore_highlight(self, idx: int) -> None:
        """Restore highlight after refresh by forcing watcher to trigger."""
        if not (0 <= idx < len(self.children)):
            return
        self.index = None
        self.index = idx

    def _get_group_name_from_item(self, item: ListItem | None) -> str | None:
        """Extract group_name from a ListItem, or None if not available."""
        if item is None or not hasattr(item, "group_name"):
            return None
        return item.group_name  # type: ignore

    def get_highlighted_group_name(self) -> str | None:
        """Get the group name of the currently highlighted item."""
        if self.index is None or not (0 <= self.index < len(self.children)):
            return None
        return self._get_group_name_from_item(self.children[self.index])  # type: ignore

    def get_group_name_at_index(self, idx: int) -> str | None:
        """Get the group name at the given index, or None if invalid."""
        if not (0 <= idx < len(self.children)):
            return None
        return self._get_group_name_from_item(self.children[idx])  # type: ignore

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        """Handle item selection (Enter key)."""
        group_name = self._get_group_name_from_item(event.item)
        if group_name:
            self.post_message(self.CategorySelected(group_name))

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        """Handle highlight change (up/down navigation)."""
        group_name = self._get_group_name_from_item(event.item)
        if group_name:
            self.post_message(self.CategoryHighlighted(group_name))


class SearchInput(Input):
    """Search input that appears at the bottom of the notification list."""

    class SearchSubmitted(Message):
        """Sent when search is submitted (Enter key)."""

        def __init__(self, query: str) -> None:
            self.query = query
            super().__init__()

    class SearchCancelled(Message):
        """Sent when search is cancelled (Escape key)."""

    def __init__(self, **kwargs):
        super().__init__(placeholder="/search...", **kwargs)

    def on_key(self, event) -> None:
        """Handle Escape to cancel search."""
        if event.key == "escape":
            event.stop()
            self.post_message(self.SearchCancelled())

    def on_input_submitted(self, event: Input.Submitted) -> None:
        """Handle Enter to submit search."""
        event.stop()
        self.post_message(self.SearchSubmitted(event.value))


class NotificationList(ListView):
    """Middle pane: list of notifications in selected category."""

    class NotificationSelected(Message):
        """Sent when a notification is selected."""

        def __init__(self, notification: Notification) -> None:
            self.notification = notification
            super().__init__()

    BINDINGS = [
        Binding("shift+down", "select_cursor_down", "Select ↓", show=False),
        Binding("shift+up", "select_cursor_up", "Select ↑", show=False),
        Binding("shift+pagedown", "select_page_down", "Select Pg↓", show=False),
        Binding("shift+pageup", "select_page_up", "Select Pg↑", show=False),
        Binding("shift+home", "select_home", "Select Home", show=False),
        Binding("shift+end", "select_end", "Select End", show=False),
    ]

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.notifications: list[Notification] = []
        self._update_counter = 0
        self._selected_id: int | None = None
        self._search_query: str = ""
        self._last_search_index: int = -1
        self._multi_selected_ids: set[int] = set()
        self._anchor_index: int | None = None

    def update_notifications(self, notifications: list[Notification]) -> None:
        """Update the notification list."""
        # Preserve selection by ID
        if self.index is not None and 0 <= self.index < len(self.notifications):
            self._selected_id = self.notifications[self.index].id

        self.notifications = notifications
        self._update_counter += 1
        counter = self._update_counter
        self._clear_selection()

        self.clear()

        if not notifications:
            self.append(ListItem(Static("[dim]No notifications[/dim]")))
            return

        new_index = 0
        # Calculate available width for summary: pane width - time prefix "[HH:MM] " (8 chars) - padding/border (4 chars)
        pane_width = self.size.width if self.size.width > 0 else 40
        max_summary_len = max(10, pane_width - 8 - 3 - 4)  # 8 for timestamp, 3 for "..."
        for i, notif in enumerate(notifications):
            time_str = notif.timestamp.strftime("%H:%M")
            summary = get_notification_display_summary(notif, max_summary_len)
            item = ListItem(
                Static(Text(f"[{time_str}] {summary}")),
                id=f"notif-{counter}-{notif.id}",
            )
            item.notification = notif  # type: ignore
            self.append(item)
            if notif.id == self._selected_id:
                new_index = i

        self.index = new_index
        self.call_after_refresh(self._restore_highlight, new_index)

    def _restore_highlight(self, idx: int) -> None:
        """Restore highlight after refresh by forcing watcher to trigger."""
        if not (0 <= idx < len(self.children)):
            return
        self.index = None
        self.index = idx

    def show_empty_prompt(self) -> None:
        """Show prompt to select a category."""
        self.clear()
        self.notifications = []
        self.append(ListItem(Static("[dim]← Select a category[/dim]")))

    def _get_notification_from_item(self, item: ListItem | None) -> Notification | None:
        """Extract notification from a ListItem, or None if not available."""
        if item is None or not hasattr(item, "notification"):
            return None
        return item.notification  # type: ignore

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        """Handle item selection (Enter key)."""
        notif = self._get_notification_from_item(event.item)
        if notif:
            self.post_message(self.NotificationSelected(notif))

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        """Handle highlight change (up/down navigation)."""
        notif = self._get_notification_from_item(event.item)
        if notif:
            self.post_message(self.NotificationSelected(notif))

    def get_selected_notification(self) -> Notification | None:
        """Get the currently highlighted notification."""
        if self.index is None or not (0 <= self.index < len(self.notifications)):
            return None
        return self.notifications[self.index]

    def search(self, query: str) -> bool:
        """
        Search for a notification matching the query in summary or body.
        Returns True if a match was found, False otherwise.
        """
        self._search_query = query.lower()
        self._last_search_index = -1
        return self.search_next()

    def search_next(self) -> bool:
        """
        Find the next notification matching the current search query.
        Returns True if a match was found, False otherwise.
        """
        if not self._search_query or not self.notifications:
            return False

        n = len(self.notifications)
        for offset in range(n):
            i = (self._last_search_index + 1 + offset) % n
            if self._matches_search(self.notifications[i]):
                self._focus_index(i)
                self._last_search_index = i
                return True

        return False

    def _matches_search(self, notif: Notification) -> bool:
        """Check if a notification matches the current search query."""
        return (
            self._search_query in notif.summary.lower() or self._search_query in notif.body.lower()
        )

    def _focus_index(self, idx: int) -> None:
        """Focus a specific index in the list."""
        if 0 <= idx < len(self.children):
            self.index = idx
            self._selected_id = self.notifications[idx].id

    def action_cursor_down(self) -> None:
        self._clear_selection()
        super().action_cursor_down()

    def action_cursor_up(self) -> None:
        self._clear_selection()
        super().action_cursor_up()

    def action_page_down(self) -> None:
        """Override ScrollView scroll-only page_down to move cursor instead."""
        self._clear_selection()
        if self.index is None:
            return
        page_size = max(1, self.size.height - 2)
        self.select_by_index(self.index + page_size)

    def action_page_up(self) -> None:
        """Override ScrollView scroll-only page_up to move cursor instead."""
        self._clear_selection()
        if self.index is None:
            return
        page_size = max(1, self.size.height - 2)
        self.select_by_index(self.index - page_size)

    def action_scroll_home(self) -> None:
        """Override ScrollView scroll-only home to move cursor instead."""
        self._clear_selection()
        self.select_by_index(0)

    def action_scroll_end(self) -> None:
        """Override ScrollView scroll-only end to move cursor instead."""
        self._clear_selection()
        if self.notifications:
            self.select_by_index(len(self.notifications) - 1)

    def select_by_index(self, idx: int) -> None:
        """Select notification at the given index, clamped to valid range."""
        if not self.notifications:
            return
        # Clamp index to valid range
        clamped_idx = min(idx, len(self.notifications) - 1)
        clamped_idx = max(0, clamped_idx)
        self._focus_index(clamped_idx)

    # --- Multi-select ---

    def _clear_selection(self) -> None:
        """Clear multi-selection state and CSS classes."""
        self._multi_selected_ids.clear()
        self._anchor_index = None
        for child in self.children:
            child.remove_class("selected")

    def _update_range_selection(self) -> None:
        """Recompute selected IDs from anchor..cursor and apply CSS classes."""
        if self._anchor_index is None or self.index is None:
            return
        lo = min(self._anchor_index, self.index)
        hi = max(self._anchor_index, self.index)
        self._multi_selected_ids.clear()
        for i, child in enumerate(self.children):
            if lo <= i <= hi and i < len(self.notifications):
                self._multi_selected_ids.add(self.notifications[i].id)
                child.add_class("selected")
            else:
                child.remove_class("selected")

    def _shift_move(self, target_index: int) -> None:
        """Common logic for shift+move: set anchor, move cursor, update selection."""
        if not self.notifications:
            return
        if self._anchor_index is None:
            self._anchor_index = self.index if self.index is not None else 0
        target_index = max(0, min(target_index, len(self.notifications) - 1))
        self._focus_index(target_index)
        self._update_range_selection()

    def get_selected_notifications(self) -> list[Notification]:
        """Return multi-selected notifications, or single highlighted if none selected."""
        if self._multi_selected_ids:
            return [n for n in self.notifications if n.id in self._multi_selected_ids]
        notif = self.get_selected_notification()
        return [notif] if notif else []

    def action_select_cursor_down(self) -> None:
        idx = (self.index if self.index is not None else 0) + 1
        self._shift_move(idx)

    def action_select_cursor_up(self) -> None:
        idx = (self.index if self.index is not None else 0) - 1
        self._shift_move(idx)

    def action_select_page_down(self) -> None:
        page_size = max(1, self.size.height - 2)
        idx = (self.index if self.index is not None else 0) + page_size
        self._shift_move(idx)

    def action_select_page_up(self) -> None:
        page_size = max(1, self.size.height - 2)
        idx = (self.index if self.index is not None else 0) - page_size
        self._shift_move(idx)

    def action_select_home(self) -> None:
        self._shift_move(0)

    def action_select_end(self) -> None:
        self._shift_move(len(self.notifications) - 1)


class DetailPanel(Static):
    """Right pane: details of selected notification."""

    def show_notification(self, notif: Notification | None) -> None:
        """Display notification details."""
        if notif is None:
            self.update("Select a notification to view details")
            return

        urgency_str = URGENCY_NAMES.get(notif.urgency, "UNKNOWN")
        try:
            self.update(f"""[bold]App:[/bold]      {rich_escape(notif.appname)}
[bold]Summary:[/bold]  {rich_escape(notif.summary)}
[bold]Time:[/bold]     {notif.timestamp.strftime("%Y-%m-%d %H:%M:%S")}
[bold]Urgency:[/bold]  {urgency_str}
[bold]Category:[/bold] {rich_escape(notif.category or "(none)")}
[bold]ID:[/bold]       {notif.id}

[bold]Body:[/bold]
{rich_escape(notif.body)}
""")
        except Exception:
            ts = notif.timestamp.strftime("%Y-%m-%d %H:%M:%S")
            plain = (
                f"App:      {notif.appname}\n"
                f"Summary:  {notif.summary}\n"
                f"Time:     {ts}\n"
                f"Urgency:  {urgency_str}\n"
                f"Category: {notif.category or '(none)'}\n"
                f"ID:       {notif.id}\n\n"
                f"Body:\n{notif.body}\n"
            )
            self.update(Text(plain))


# =============================================================================
# Main Application
# =============================================================================


class DunstExplorer(App):
    """Textual TUI application for exploring dunst notifications."""

    CSS = """
    #categories {
        width: 25%;
        border: solid $primary;
    }
    #mid-pane {
        width: 35%;
        border: solid $secondary;
    }
    #notifications {
        height: 1fr;
    }
    #search-input {
        dock: bottom;
        height: auto;
        display: none;
    }
    #search-input.visible {
        display: block;
    }
    #details {
        width: 40%;
        border: solid $accent;
        padding: 1;
    }
    ListView > ListItem.--highlight {
        background: $accent;
    }
    ListView > ListItem.selected {
        background: $primary 30%;
    }
    """

    BINDINGS = [
        Binding("q", "quit", "Quit"),
        # Binding("escape", "quit", "Quit", show=False),
        Binding("r", "refresh", "Refresh"),
        Binding("d", "delete", "Delete"),
        Binding("delete", "delete", "Delete", show=False),
        Binding("backspace", "delete", "Delete", show=False),
        Binding("c", "clear_all", "Clear All"),
        Binding("j", "cursor_down", "↓", show=False),
        Binding("k", "cursor_up", "↑", show=False),
        Binding("up", "notification_cursor_up", "Notification ↑", show=False, priority=True),
        Binding("down", "notification_cursor_down", "Notification ↓", show=False, priority=True),
        Binding("alt+up", "category_cursor_up", "Category ↑", show=False, priority=True),
        Binding("alt+down", "category_cursor_down", "Category ↓", show=False, priority=True),
        Binding("slash", "start_search", "Search", show=True),
        Binding("n", "search_next", "Next Search", show=True),
        # Number keys to select categories by index (9 = last category, browser-tab style)
        Binding("1", "select_category_0", "[1-9] Select Grp N", show=True),
        Binding("2", "select_category_1", "", show=False),
        Binding("3", "select_category_2", "", show=False),
        Binding("4", "select_category_3", "", show=False),
        Binding("5", "select_category_4", "", show=False),
        Binding("6", "select_category_5", "", show=False),
        Binding("7", "select_category_6", "", show=False),
        Binding("8", "select_category_7", "", show=False),
        Binding("9", "select_last_category", "", show=False),
    ]

    current_group: reactive[str | None] = reactive(None)

    def __init__(self):
        super().__init__()
        self.db = NotificationDB()
        self.service = NotificationService(self.db, load_custom_rule())
        self.category_list: CategoryList
        self.notification_list: NotificationList
        self.detail_panel: DetailPanel
        self.search_input: SearchInput
        self._last_user_input_time = time.monotonic()
        self._search_active = False

    def compose(self) -> ComposeResult:
        """Create the UI layout."""
        with Horizontal():
            self.category_list = CategoryList(id="categories")
            yield self.category_list
            with Vertical(id="mid-pane"):
                self.notification_list = NotificationList(id="notifications")
                yield self.notification_list
                self.search_input = SearchInput(id="search-input")
                yield self.search_input
            self.detail_panel = DetailPanel(id="details")
            yield self.detail_panel
        yield Footer()

    def on_mount(self) -> None:
        """Start polling when app mounts."""
        self.notification_list.focus()
        self.notification_list.show_empty_prompt()
        self.detail_panel.show_notification(None)
        self._poll_task = asyncio.create_task(self._poll_loop())
        asyncio.create_task(self._fetch_and_update())

    def on_key(self, _event) -> None:
        """Track user input for idle detection."""
        self._last_user_input_time = time.monotonic()

    async def _poll_loop(self) -> None:
        """Background polling loop."""
        while True:
            await asyncio.sleep(POLL_INTERVAL_SECONDS)
            # Only auto-refresh if user has been idle
            idle_time = time.monotonic() - self._last_user_input_time
            if idle_time >= IDLE_THRESHOLD_SECONDS:
                await self._fetch_and_update()

    async def _fetch_and_update(self) -> None:
        """Fetch notifications and update store."""
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.service.fetch_and_store)
        self.call_later(self._do_ui_refresh)

    def _do_ui_refresh(self) -> None:
        """Refresh UI elements."""
        groups = self.service.refresh_groups()
        self.category_list.update_groups(groups)
        if self.current_group:
            notifications = self.service.get_notifications_in_group(self.current_group)
            self.notification_list.update_notifications(notifications)

    def action_refresh(self) -> None:
        """Manual refresh triggered by hotkey."""
        # Reload custom rules from disk
        self.service.custom_rule_fn = load_custom_rule(force_reload=True)
        asyncio.create_task(self._fetch_and_update())

    def _load_group(self, group_name: str, focus: bool = False) -> None:
        """Load notifications for a group.

        Args:
            group_name: The group to load.
            focus: If True, focus notification list and show selected notification.
                   If False, preview mode - show first notification in detail panel.
        """
        self.current_group = group_name
        notifications = self.service.get_notifications_in_group(group_name)
        self.notification_list.update_notifications(notifications)

        if focus:
            self.notification_list.focus()
            self._update_for_current_selection()
        else:
            first_notif = notifications[0] if notifications else None
            self.detail_panel.show_notification(first_notif)

    def on_category_list_category_selected(self, event: CategoryList.CategorySelected) -> None:
        """Handle category selection (Enter key) - moves focus to middle pane."""
        self._load_group(event.group_name, focus=True)

    def on_category_list_category_highlighted(
        self, event: CategoryList.CategoryHighlighted
    ) -> None:
        """Handle category highlight (up/down) - updates content but keeps focus."""
        self._load_group(event.group_name)

    def on_notification_list_notification_selected(
        self, event: NotificationList.NotificationSelected
    ) -> None:
        """Handle notification selection."""
        self.detail_panel.show_notification(event.notification)

    def _update_for_current_selection(self) -> None:
        """Update details for the selected notification."""
        notif = self.notification_list.get_selected_notification()
        self.detail_panel.show_notification(notif)

    def _update_detail_from_category(self) -> None:
        """Load notifications for highlighted category and show first in detail."""
        group_name = self.category_list.get_highlighted_group_name()
        if group_name:
            self._load_group(group_name)

    def action_cursor_down(self) -> None:
        """Move cursor down in current list."""
        focused = self.focused
        if not isinstance(focused, ListView):
            return
        focused.action_cursor_down()
        self._update_for_current_selection()

    def action_cursor_up(self) -> None:
        """Move cursor up in current list."""
        focused = self.focused
        if not isinstance(focused, ListView):
            return
        focused.action_cursor_up()
        self._update_for_current_selection()

    def action_notification_cursor_down(self) -> None:
        """Move the notification-list cursor down, regardless of focus."""
        self.notification_list.action_cursor_down()
        self.detail_panel.show_notification(self.notification_list.get_selected_notification())

    def action_notification_cursor_up(self) -> None:
        """Move the notification-list cursor up, regardless of focus."""
        self.notification_list.action_cursor_up()
        self.detail_panel.show_notification(self.notification_list.get_selected_notification())

    def action_category_cursor_down(self) -> None:
        """Move the category-list cursor down, regardless of focus."""
        self.category_list.action_cursor_down()
        self._update_detail_from_category()

    def action_category_cursor_up(self) -> None:
        """Move the category-list cursor up, regardless of focus."""
        self.category_list.action_cursor_up()
        self._update_detail_from_category()

    def action_delete(self) -> None:
        """Delete the selected notification(s)."""
        selected = self.notification_list.get_selected_notifications()
        if not selected:
            return
        # Remember the index before deletion
        deleted_index = (
            self.notification_list.index if self.notification_list.index is not None else 0
        )
        if len(selected) == 1:
            self.service.delete_notification(selected[0].id)
        else:
            self.service.delete_notifications([n.id for n in selected])
        self.notification_list._clear_selection()
        self._do_ui_refresh()
        # Restore selection to the same index (or last item if out of bounds)
        self.notification_list.select_by_index(deleted_index)
        self._update_for_current_selection()

    def action_clear_all(self) -> None:
        """Clear all notifications (in current group if selected, else all)."""
        if self.current_group:
            self.service.clear_group(self.current_group)
        else:
            self.service.clear_all()
        self._do_ui_refresh()
        self.notification_list.select_by_index(0)
        self._update_for_current_selection()

    def action_start_search(self) -> None:
        """Start search mode for the notification list."""
        self._search_active = True
        self.search_input.add_class("visible")
        self.search_input.value = ""
        self.search_input.focus()

    def action_search_next(self) -> None:
        """Find the next search match."""
        if not self.notification_list._search_query:
            return
        if self.notification_list.search_next():
            self._update_for_current_selection()
        else:
            self.notify("No results found", severity="warning", timeout=2)

    def _hide_search(self) -> None:
        """Hide the search input and return focus to notification list."""
        self._search_active = False
        self.search_input.remove_class("visible")
        self.notification_list.focus()

    def on_search_input_search_submitted(self, event: SearchInput.SearchSubmitted) -> None:
        """Handle search submission."""
        query = event.query.strip()
        self._hide_search()
        if not query:
            return
        if not self.notification_list.search(query):
            self.notify("No results found", severity="warning", timeout=2)
            return
        self._update_for_current_selection()

    def on_search_input_search_cancelled(self, _event: SearchInput.SearchCancelled) -> None:
        """Handle search cancellation."""
        self._hide_search()

    def _select_category_by_index(self, index: int) -> None:
        """Select a category by index in the left pane."""
        group_name = self.category_list.get_group_name_at_index(index)
        if not group_name:
            return
        self.category_list.index = index
        self._load_group(group_name, focus=True)

    def action_select_category_0(self) -> None:
        """Select category at index 0 (key: 1)."""
        self._select_category_by_index(0)

    def action_select_category_1(self) -> None:
        """Select category at index 1 (key: 2)."""
        self._select_category_by_index(1)

    def action_select_category_2(self) -> None:
        """Select category at index 2 (key: 3)."""
        self._select_category_by_index(2)

    def action_select_category_3(self) -> None:
        """Select category at index 3 (key: 4)."""
        self._select_category_by_index(3)

    def action_select_category_4(self) -> None:
        """Select category at index 4 (key: 5)."""
        self._select_category_by_index(4)

    def action_select_category_5(self) -> None:
        """Select category at index 5 (key: 6)."""
        self._select_category_by_index(5)

    def action_select_category_6(self) -> None:
        """Select category at index 6 (key: 7)."""
        self._select_category_by_index(6)

    def action_select_category_7(self) -> None:
        """Select category at index 7 (key: 8)."""
        self._select_category_by_index(7)

    def action_select_last_category(self) -> None:
        """Select the last category (key: 9), like Ctrl+9 in web browsers."""
        self._select_category_by_index(len(self.category_list.children) - 1)


def setup_logging() -> None:
    """Send logs to LOG_PATH only (stderr would corrupt the TUI); rotate daily."""
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    logzero.logfile(None, disableStderrLogger=True)
    handler = TimedRotatingFileHandler(LOG_PATH, when="midnight", backupCount=LOG_RETENTION_DAYS)
    handler.setFormatter(logzero.LogFormatter(color=False))
    logger.addHandler(handler)
    logger.info(f"dunst_explorer started, logging to {LOG_PATH.resolve()}")


if __name__ == "__main__":
    setup_logging()
    DunstExplorer().run()
