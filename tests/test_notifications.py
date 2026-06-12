"""Notification tests (P8): sinks, levels, redaction in messages."""

from __future__ import annotations

from healer.notifications import (
    CollectingNotifier,
    Notification,
    NotificationLevel,
    NullNotifier,
)


async def test_null_notifier_drops() -> None:
    n = NullNotifier()
    await n.notify(Notification(level=NotificationLevel.INFO, title="x"))
    # Nothing to assert beyond "does not raise".


async def test_collecting_notifier_records() -> None:
    n = CollectingNotifier()
    await n.notify(
        Notification(level=NotificationLevel.CRITICAL, title="escalation", run_id="r1")
    )
    assert len(n.sent) == 1
    assert n.sent[0].level is NotificationLevel.CRITICAL
    assert n.sent[0].run_id == "r1"
