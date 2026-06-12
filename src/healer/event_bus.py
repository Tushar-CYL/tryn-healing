"""Bounded async event bus (in-process pub/sub with backpressure).

The bus decouples producers (the orchestrator emitting facts) from consumers
(the detector, the UI's SSE stream, audit). It is intentionally small but
embodies two robustness pillars:

* **Backpressure** — each subscriber has a *bounded* queue. If a slow consumer
  falls behind, publishing applies backpressure (``publish``) or fails fast
  (``publish_nowait``) instead of letting memory grow without limit under a
  flood of failure events.
* **Fault isolation** — one subscriber's slowness or a full queue never blocks
  the others; delivery to each subscriber is independent.

The interface (``publish`` / ``subscribe``) is deliberately transport-agnostic
so it can later be backed by Redis or RabbitMQ for horizontal scale without
changing call sites.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator

from healer.models import Event


class BackpressureError(RuntimeError):
    """Raised by :meth:`EventBus.publish_nowait` when a subscriber queue is full."""


class _Subscription:
    def __init__(self, maxsize: int) -> None:
        self.queue: asyncio.Queue[Event] = asyncio.Queue(maxsize=maxsize)
        # Set when the subscription is torn down (unsubscribe or bus close); used
        # to wake a consumer that is blocked waiting on an empty queue.
        self.closed = asyncio.Event()


class EventBus:
    """A minimal, bounded, fan-out async event bus."""

    def __init__(self, maxsize: int = 1000) -> None:
        if maxsize < 1:
            raise ValueError("maxsize must be >= 1")
        self._maxsize = maxsize
        self._subs: set[_Subscription] = set()
        self._lock = asyncio.Lock()
        self._closed = False

    @property
    def subscriber_count(self) -> int:
        return len(self._subs)

    async def publish(self, ev: Event, *, timeout: float | None = None) -> None:
        """Deliver ``ev`` to every subscriber, awaiting space (backpressure).

        If a subscriber's bounded queue is full this awaits room rather than
        dropping the event or growing unbounded. ``timeout`` caps how long to
        wait per subscriber before raising :class:`BackpressureError`.
        """

        if self._closed:
            raise RuntimeError("event bus is closed")
        async with self._lock:
            subs = list(self._subs)
        for sub in subs:
            try:
                if timeout is None:
                    await sub.queue.put(ev)
                else:
                    await asyncio.wait_for(sub.queue.put(ev), timeout=timeout)
            except asyncio.TimeoutError as exc:  # noqa: UP041 - explicit for clarity
                raise BackpressureError(
                    "subscriber queue full; backpressure timeout exceeded"
                ) from exc

    def publish_nowait(self, ev: Event) -> None:
        """Non-blocking publish; raises :class:`BackpressureError` if any queue is full."""

        if self._closed:
            raise RuntimeError("event bus is closed")
        for sub in list(self._subs):
            try:
                sub.queue.put_nowait(ev)
            except asyncio.QueueFull as exc:
                raise BackpressureError("subscriber queue full") from exc

    @contextlib.asynccontextmanager
    async def subscribe(self, maxsize: int | None = None) -> AsyncIterator[AsyncIterator[Event]]:
        """Subscribe for the duration of an ``async with`` block.

        Yields an async iterator of events. The subscription's bounded queue is
        registered on entry and cleaned up on exit, so leaks are impossible even
        if the consumer raises.
        """

        sub = _Subscription(maxsize or self._maxsize)
        async with self._lock:
            self._subs.add(sub)
        try:
            yield self._iterate(sub)
        finally:
            sub.closed.set()  # wake the consumer if it is blocked on get()
            async with self._lock:
                self._subs.discard(sub)

    async def _iterate(self, sub: _Subscription) -> AsyncIterator[Event]:
        while True:
            get_task = asyncio.ensure_future(sub.queue.get())
            close_task = asyncio.ensure_future(sub.closed.wait())
            try:
                await asyncio.wait(
                    {get_task, close_task}, return_when=asyncio.FIRST_COMPLETED
                )
            finally:
                close_task.cancel()
            if get_task.done() and not get_task.cancelled():
                yield get_task.result()
            else:
                get_task.cancel()
                return

    async def close(self) -> None:
        self._closed = True
        async with self._lock:
            for sub in self._subs:
                sub.closed.set()  # unblock every consumer
            self._subs.clear()
