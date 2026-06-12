"""Event-bus tests: fan-out delivery and bounded backpressure."""

from __future__ import annotations

import asyncio

import pytest

from healer.event_bus import BackpressureError, EventBus
from healer.models import Event, EventType


def _ev(key: str) -> Event:
    return Event(run_id="r", type=EventType.STEP_STARTED, idempotency_key=key)


async def test_fanout_delivers_to_all_subscribers(bus: EventBus) -> None:
    async with bus.subscribe() as sub_a, bus.subscribe() as sub_b:
        await bus.publish(_ev("k1"))
        a = await asyncio.wait_for(anext(sub_a), timeout=1)
        b = await asyncio.wait_for(anext(sub_b), timeout=1)
        assert a.idempotency_key == "k1"
        assert b.idempotency_key == "k1"


async def test_publish_nowait_raises_backpressure_when_full() -> None:
    bus = EventBus(maxsize=1)
    try:
        async with bus.subscribe(maxsize=1):
            bus.publish_nowait(_ev("k1"))  # fills the queue
            with pytest.raises(BackpressureError):
                bus.publish_nowait(_ev("k2"))  # no room -> fail fast
    finally:
        await bus.close()


async def test_publish_timeout_raises_backpressure() -> None:
    bus = EventBus(maxsize=1)
    try:
        async with bus.subscribe(maxsize=1):
            await bus.publish(_ev("k1"))
            with pytest.raises(BackpressureError):
                await bus.publish(_ev("k2"), timeout=0.05)
    finally:
        await bus.close()


async def test_no_subscriber_leak_after_block(bus: EventBus) -> None:
    async with bus.subscribe():
        assert bus.subscriber_count == 1
    assert bus.subscriber_count == 0


async def test_close_wakes_blocked_consumer() -> None:
    # A consumer blocked on an empty queue must exit cleanly when the bus closes
    # (this is what makes the SSE stream tear down without hanging).
    bus = EventBus(maxsize=10)
    received: list[Event] = []

    async def consume() -> None:
        async with bus.subscribe() as sub:
            async for ev in sub:
                received.append(ev)

    task = asyncio.create_task(consume())
    await asyncio.sleep(0.05)  # let the consumer block on get()
    await bus.close()
    # The consumer should finish promptly rather than hang forever.
    await asyncio.wait_for(task, timeout=1.0)
    assert received == []


async def test_unsubscribe_wakes_blocked_consumer(bus: EventBus) -> None:
    # Exiting the `async with` while a consumer is blocked also wakes it.
    async def consume(sub) -> None:
        async for _ev in sub:
            pass

    async with bus.subscribe() as sub:
        task = asyncio.create_task(consume(sub))
        await asyncio.sleep(0.05)
    # Block exited -> subscription closed -> consumer must end.
    await asyncio.wait_for(task, timeout=1.0)
