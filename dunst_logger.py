#!/usr/bin/env python3
"""
dunst_logger.py - Simple notification logger for dunst.

Polls dunst history and logs new notifications in human-readable format.
"""

import time

from logzero import logger

from dunst_common import Notification, fetch_dunst_history

POLL_INTERVAL_SECONDS = 2.0
MAX_SEEN_IDS = 10000

URGENCY_SYMBOLS = {
    0: "[-]",  # LOW
    1: "[*]",  # NORMAL
    2: "[!]",  # CRITICAL
}


class NotificationLogger:
    def __init__(self):
        self.seen_ids: set[tuple[int, int]] = set()

    def run(self) -> None:
        """Main polling loop."""
        logger.info("Starting dunst notification logger")
        logger.info(f"Poll interval: {POLL_INTERVAL_SECONDS}s")

        # Mark existing notifications as seen on startup
        notifications = fetch_dunst_history()
        for notif in notifications:
            self.seen_ids.add(notif.dedup_key)
        logger.info(f"Marked {len(self.seen_ids)} existing notifications as seen")

        while True:
            time.sleep(POLL_INTERVAL_SECONDS)
            self._poll_and_log()

    def _poll_and_log(self) -> None:
        """Poll dunst history and log new notifications."""
        notifications = fetch_dunst_history()

        for notif in notifications:
            if notif.dedup_key in self.seen_ids:
                continue

            self.seen_ids.add(notif.dedup_key)
            self._log_notification(notif)

        # Prune old IDs to prevent memory bloat
        if len(self.seen_ids) > MAX_SEEN_IDS:
            current_ids = {n.dedup_key for n in notifications}
            self.seen_ids = current_ids

    def _log_notification(self, notif: Notification) -> None:
        """Log a notification in human-readable format."""
        symbol = URGENCY_SYMBOLS.get(notif.urgency, "[?]")
        time_str = notif.timestamp.strftime("%Y-%m-%d %H:%M:%S")

        log_funcs = {
            0: logger.debug,  # LOW
            1: logger.info,  # NORMAL
            2: logger.error,  # CRITICAL
        }
        log_func = log_funcs.get(notif.urgency, logger.info)
        log_func(f"{symbol} [{time_str}] {notif.appname}: {notif.summary}")

        if notif.body:
            body_preview = notif.body[:200].replace("\n", " / ").replace("\r", "")
            if len(body_preview) >= 80:
                body_preview = body_preview[:77] + "..."
            logger.debug(f"    Body: {body_preview}")


if __name__ == "__main__":
    try:
        NotificationLogger().run()
    except KeyboardInterrupt:
        logger.info("Shutting down")
