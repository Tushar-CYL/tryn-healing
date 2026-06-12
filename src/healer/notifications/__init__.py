"""Notifications — alert humans on the events that matter.

Most heals are silent and automatic; humans only need to hear about the
exceptions: an **escalation** (the agent could not safely fix something) or a
**heal applied** to a critical pipeline. This module defines a small
:class:`Notifier` protocol plus sinks:

* :class:`NullNotifier` — default no-op.
* :class:`CollectingNotifier` — records notifications (tests / in-process UI).
* :class:`WebhookNotifier` — posts to a Slack/Teams/generic incoming webhook
  (optional ``server`` extra for httpx).

Notification content is redacted before sending, so alerts never leak secrets.
"""

from healer.notifications.notifier import (
    CollectingNotifier,
    LevelFilterNotifier,
    Notification,
    NotificationLevel,
    NullNotifier,
    WebhookNotifier,
    build_notifier,
)

__all__ = [
    "Notification",
    "NotificationLevel",
    "NullNotifier",
    "CollectingNotifier",
    "WebhookNotifier",
    "LevelFilterNotifier",
    "build_notifier",
]
