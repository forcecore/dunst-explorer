#!/usr/bin/env python3
"""
rules.py - Custom notification filtering and modification.

This is a TEMPLATE file. Copy it to ~/.config/dunst-tap/rules.py to customize.

Users implement custom_rule() to filter/modify notifications:
- Return notification unchanged: default grouping by appname is applied
- Return None: notification is discarded
- Modify and return: modifications are applied (group_name, use_merged_summary, etc.)
"""

from dunst_common import Notification


def custom_rule(notification: Notification) -> Notification | None:
    """
    Custom rule for filtering and modifying notifications.

    Args:
        notification: The incoming notification (can be modified in-place)

    Returns:
        - The notification (modified or not): keeps it
        - None: discards the notification

    Available fields to read/modify:
        notification.id: int
        notification.appname: str
        notification.summary: str
        notification.body: str
        notification.category: str
        notification.group_name: str | None  - set to override default grouping
        notification.use_merged_summary: bool - set True to show summary+body merged

    Examples:
        # Discard break time notifications
        if "BREAK TIME" in notification.summary:
            return None

        # Merge summary+body for Slack
        if notification.appname and "slack" in notification.appname.lower():
            notification.use_merged_summary = True
            return notification

        # Assign custom group
        if notification.appname and "telegram" in notification.appname.lower():
            notification.group_name = "Messaging"
            notification.use_merged_summary = True
            return notification

        return notification
    """
    # Default: pass through unchanged
    return notification
