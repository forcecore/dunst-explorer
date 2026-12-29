#!/usr/bin/env python3
"""
notification_service.py - Service layer for notification operations.
"""

from enum import Enum

from logzero import logger as log

from dunst_common import Notification, fetch_dunst_history
from notification_db import NotificationDB
from rule_loader import CustomRuleFn

MAX_UNREAD_PER_GROUP = 1000


class AllGroup(Enum):
    """The "All notifications" view. Not a str, so no rule-assigned group name can equal it."""

    ALL = "All notifications"


ALL_GROUP = AllGroup.ALL
GroupKey = str | AllGroup


class NotificationService:
    def __init__(self, db: NotificationDB, custom_rule_fn: CustomRuleFn) -> None:
        self.db = db
        self.custom_rule_fn = custom_rule_fn
        self.notis_by_id: dict[int, Notification] = {}
        self.notis_by_group: dict[str, list[Notification]] = {}
        self.refresh_groups()

    def _apply_rule(self, notif: Notification) -> Notification | None:
        """Apply custom rule and set default group. Returns None if discarded."""
        try:
            result = self.custom_rule_fn(notif)
        except Exception as e:
            log.error(f"Error applying custom rule to notification {notif.id}: {e}")
            return self._make_error_notif(notif)

        if result is None:
            return None
        if not isinstance(result, Notification):
            log.error(f"Custom rule returned invalid type for notification {notif.id}")
            return self._make_error_notif(notif)

        if not result.group_name:
            result.group_name = result.appname or "[Unknown]"
        return result

    def _make_error_notif(self, notif: Notification) -> Notification:
        """Return a notification marked as having a rule error."""
        notif.group_name = "[RULE ERROR]"
        return notif

    def refresh_groups(self) -> dict[str, int]:
        """Reload from DB, rebuild caches, return group counts."""
        self.notis_by_id.clear()
        self.notis_by_group.clear()

        for notif in self.db.get_all_notifications():
            result = self._apply_rule(notif)
            if result is None:
                continue
            self.notis_by_id[result.id] = result
            self.notis_by_group.setdefault(result.group_name, []).append(result)

        self._delete_old_notifications()
        return {group: len(notifs) for group, notifs in self.notis_by_group.items()}

    def fetch_and_store(self) -> tuple[int, int]:
        """Fetch from dunst, apply rules, store new ones. Returns (new, discarded)."""
        new_count = 0
        discard_count = 0

        for notif in fetch_dunst_history():
            # Identity must come from the database, not from dunst's id: that
            # counter restarts at 1 on every dunst restart.
            if self.db.exists(notif):
                continue

            result = self._apply_rule(notif)
            if result is None:
                discard_count += 1
                continue

            row_id = self.db.insert(result)
            if row_id is None:
                continue

            result.id = row_id
            self.notis_by_id[row_id] = result
            self.notis_by_group.setdefault(result.group_name, []).append(result)
            new_count += 1

        self._delete_old_notifications()
        if new_count > 0:
            log.debug(f"Added {new_count} new notifications ({discard_count} discarded)")

        return new_count, discard_count

    def get_notifications_in_group(self, group_name: GroupKey) -> list[Notification]:
        if group_name is ALL_GROUP:
            # Snapshot first: fetch_and_store() may be adding entries from a worker thread.
            notifications = list(self.notis_by_id.values())
            return sorted(notifications, key=lambda n: n.timestamp, reverse=True)
        return self.notis_by_group.get(group_name, [])

    def _delete_old_notifications(self) -> None:
        """Soft-delete all but the newest unread notifications in each group."""
        old_ids: list[int] = []
        for notifications in self.notis_by_group.values():
            notifications.sort(key=lambda notification: notification.timestamp, reverse=True)
            old_ids.extend(notification.id for notification in notifications[MAX_UNREAD_PER_GROUP:])

        if old_ids:
            self.delete_notifications(old_ids)
            log.info(
                f"Auto-deleted {len(old_ids)} old notifications; "
                f"kept {MAX_UNREAD_PER_GROUP} unread per group"
            )

    def delete_notification(self, notif_id: int) -> None:
        self.db.mark_deleted(notif_id)
        notif = self.notis_by_id.pop(notif_id, None)
        if notif and notif.group_name in self.notis_by_group:
            notis = self.notis_by_group[notif.group_name]
            notis.remove(notif)
            if not self.notis_by_group[notif.group_name]:
                del self.notis_by_group[notif.group_name]
        log.info(f"Deleted notification {notif_id}")

    def delete_notifications(self, notif_ids: list[int]) -> None:
        """Batch delete multiple notifications by ID."""
        self.db.mark_deleted_bulk(notif_ids)
        for nid in notif_ids:
            notif = self.notis_by_id.pop(nid, None)
            if notif and notif.group_name in self.notis_by_group:
                notis = self.notis_by_group[notif.group_name]
                if notif in notis:
                    notis.remove(notif)
                if not notis:
                    del self.notis_by_group[notif.group_name]
        log.info(f"Deleted {len(notif_ids)} notifications")

    def clear_group(self, group_name: str) -> int:
        notifs = self.notis_by_group.pop(group_name, [])
        for n in notifs:
            self.notis_by_id.pop(n.id, None)
        count = self.db.mark_deleted_bulk([n.id for n in notifs])
        log.info(f"Cleared {count} notifications in group '{group_name}'")
        return count

    def clear_all(self) -> int:
        count = self.db.mark_all_deleted()
        self.notis_by_id.clear()
        self.notis_by_group.clear()
        log.info(f"Cleared {count} notifications")
        return count
