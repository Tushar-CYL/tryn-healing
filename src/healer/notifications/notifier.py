"""Notifier protocol and built-in sinks."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from healer.models import utcnow
from healer.security.redaction import redact, redact_text


class NotificationLevel(StrEnum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class Notification(BaseModel):
    """A message about a noteworthy heal event."""

    model_config = ConfigDict(frozen=True)

    level: NotificationLevel
    title: str
    message: str = ""
    run_id: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: Any = Field(default_factory=utcnow)


@runtime_checkable
class Notifier(Protocol):
    """Sink for notifications."""

    async def notify(self, notification: Notification) -> None: ...


class NullNotifier:
    """Default sink that drops notifications."""

    async def notify(self, notification: Notification) -> None:  # noqa: D102
        return None


class CollectingNotifier:
    """In-memory sink used by tests and the in-process UI feed."""

    def __init__(self) -> None:
        self.sent: list[Notification] = []

    async def notify(self, notification: Notification) -> None:
        self.sent.append(notification)


class WebhookNotifier:
    """Posts notifications to a Slack/Teams/generic incoming webhook.

    Content is redacted before sending. ``httpx`` is imported lazily so this sink
    only requires the ``server`` extra when actually used.
    """

    def __init__(self, webhook_url: str, *, timeout: float = 5.0) -> None:
        self._url = webhook_url
        self._timeout = timeout

    async def notify(self, notification: Notification) -> None:
        try:
            import httpx
        except ImportError as exc:  # pragma: no cover - dep guard
            raise RuntimeError(
                'WebhookNotifier needs httpx: pip install "pipeline-mcp[server]"'
            ) from exc

        payload = {
            "text": (
                f"[{notification.level.value.upper()}] {redact_text(notification.title)}\n"
                f"{redact_text(notification.message)}"
            ),
            "level": notification.level.value,
            "run_id": notification.run_id,
            "details": redact(notification.details),
        }
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            await client.post(self._url, json=payload)


_LEVEL_ORDER = {
    NotificationLevel.INFO: 0,
    NotificationLevel.WARNING: 1,
    NotificationLevel.CRITICAL: 2,
}


class LevelFilterNotifier:
    """Wraps a notifier, forwarding only notifications at/above a minimum level."""

    def __init__(self, inner: Notifier, min_level: NotificationLevel) -> None:
        self._inner = inner
        self._min = _LEVEL_ORDER.get(min_level, 1)

    async def notify(self, notification: Notification) -> None:
        if _LEVEL_ORDER.get(notification.level, 0) >= self._min:
            await self._inner.notify(notification)


def build_notifier(
    webhook_url: str | None, *, min_level: str = "warning"
) -> Notifier:
    """Build the configured notifier.

    Returns a level-filtered :class:`WebhookNotifier` when a URL is set, else a
    :class:`NullNotifier`. This is the single place the app decides where alerts
    go, driven by ``HEALER_NOTIFY_WEBHOOK`` / ``HEALER_NOTIFY_MIN_LEVEL``.
    """

    if not webhook_url:
        return NullNotifier()
    try:
        level = NotificationLevel(min_level.lower())
    except ValueError:
        level = NotificationLevel.WARNING
    return LevelFilterNotifier(WebhookNotifier(webhook_url), level)
