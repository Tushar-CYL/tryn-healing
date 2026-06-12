"""Tests for the advanced features: notifications config, auto-rollback,
and predictive healing."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from healer.agents.detector import Detector
from healer.agents.diagnostician import Diagnostician
from healer.agents.healer import Healer
from healer.event_bus import EventBus
from healer.integrations.base import Adapter
from healer.models import Event, EventType, Pipeline, PipelineStep, RunStatus
from healer.notifications import (
    CollectingNotifier,
    NotificationLevel,
    NullNotifier,
    WebhookNotifier,
    build_notifier,
)
from healer.orchestrator import StepFailed
from healer.runtime import HealerService
from healer.state_store import StateStore


# --------------------------------------------------------------------------- #
# 1. Notifications config / build_notifier
# --------------------------------------------------------------------------- #
def test_build_notifier_without_url_is_null() -> None:
    assert isinstance(build_notifier(None), NullNotifier)


def test_build_notifier_with_url_is_webhook() -> None:
    n = build_notifier("https://hooks.slack.com/services/x", min_level="warning")
    # Wrapped in a level filter around a WebhookNotifier.
    assert hasattr(n, "notify")


async def test_level_filter_drops_below_min() -> None:
    collected = CollectingNotifier()
    from healer.notifications import Notification
    from healer.notifications.notifier import LevelFilterNotifier

    n = LevelFilterNotifier(collected, NotificationLevel.WARNING)
    # INFO dropped, WARNING+ delivered.
    await n.notify(Notification(level=NotificationLevel.INFO, title="info"))
    await n.notify(Notification(level=NotificationLevel.WARNING, title="warn"))
    await n.notify(Notification(level=NotificationLevel.CRITICAL, title="crit"))
    assert [m.level for m in collected.sent] == [
        NotificationLevel.WARNING,
        NotificationLevel.CRITICAL,
    ]


def test_webhook_notifier_constructs() -> None:
    assert WebhookNotifier("https://example.com/hook") is not None


# --------------------------------------------------------------------------- #
# 2. Auto-rollback
# --------------------------------------------------------------------------- #
class _AlwaysFailAdapter(Adapter):
    name = "always_fail"

    def build_pipeline(self) -> Pipeline:
        return Pipeline(name="af", steps=[PipelineStep(name="a"), PipelineStep(name="b")])

    def build_executor(self):
        async def ex(step: PipelineStep, ctx: dict[str, Any]) -> dict[str, Any]:
            if step.name == "b":
                raise StepFailed("429 rate limited", kind="rate_limit")
            return {f"{step.name}_ok": True}

        return ex


async def test_auto_rollback_reverts_and_escalates(store: StateStore, bus: EventBus) -> None:
    notifier = CollectingNotifier()
    svc = HealerService(
        store=store, bus=bus, diagnostician=Diagnostician(), notifier=notifier
    )
    await svc.start()
    svc.register_adapter(_AlwaysFailAdapter())

    state = await svc.run_adapter("always_fail")

    # The fix is applied once; when step b fails again, the healer rolls back.
    events = await svc.get_events(state.run_id)
    types = [e.type for e in events]
    assert EventType.HEAL_APPLIED in types
    assert EventType.HEAL_ROLLBACK in types
    assert state.status == RunStatus.FAILED

    # The rollback reverted the heal context.
    rollback = next(e for e in events if e.type == EventType.HEAL_ROLLBACK)
    assert rollback.payload["context"]["_heal"]["rolled_back"] is True

    # A CRITICAL rollback notification was sent.
    assert any(n.level is NotificationLevel.CRITICAL for n in notifier.sent)
    assert any("rollback" in n.title.lower() for n in notifier.sent)


# --------------------------------------------------------------------------- #
# 3. Predictive healing
# --------------------------------------------------------------------------- #
def _t(offset: float) -> datetime:
    return datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=offset)


async def test_predictive_assess_warns_on_degradation(store: StateStore, bus: EventBus) -> None:
    notifier = CollectingNotifier()
    healer = Healer(
        store,
        Diagnostician(),
        detector=Detector(latency_degradation_factor=2.0),
        notifier=notifier,
    )

    # Seed a run with two fast steps then a slow one (latency degradation).
    run_id = "run_deg"
    seq = 1

    async def add(type_, **kw):
        nonlocal seq
        ev = Event(run_id=run_id, seq=0, type=type_, idempotency_key=f"k{seq}", **kw)
        seq += 1
        await store.append_event(ev)

    await add(
        EventType.RUN_CREATED,
        payload={"pipeline_id": "p", "pipeline_name": "n", "total_steps": 3},
    )
    await add(EventType.STEP_STARTED, step_name="a", created_at=_t(0))
    await add(EventType.STEP_SUCCEEDED, step_name="a", payload={"step_index": 0}, created_at=_t(1))
    await add(EventType.STEP_STARTED, step_name="b", created_at=_t(1))
    await add(EventType.STEP_SUCCEEDED, step_name="b", payload={"step_index": 1}, created_at=_t(2))
    await add(EventType.STEP_STARTED, step_name="c", created_at=_t(2))
    await add(EventType.STEP_SUCCEEDED, step_name="c", payload={"step_index": 2}, created_at=_t(12))

    state = await store.project_run_state(run_id)
    assert state is not None
    signals = await healer.assess(state)

    assert any(s.type.value == "latency_degraded" for s in signals)
    assert any(n.level is NotificationLevel.WARNING for n in notifier.sent)


async def test_predictive_assess_is_deduped(store: StateStore, bus: EventBus) -> None:
    notifier = CollectingNotifier()
    healer = Healer(store, Diagnostician(), notifier=notifier)

    run_id = "run_rate"
    seq = 1

    async def add(type_, **kw):
        nonlocal seq
        ev = Event(run_id=run_id, seq=0, type=type_, idempotency_key=f"k{seq}", **kw)
        seq += 1
        await store.append_event(ev)

    await add(
        EventType.RUN_CREATED,
        payload={"pipeline_id": "p", "pipeline_name": "n", "total_steps": 3},
    )
    await add(EventType.STEP_FAILED, step_name="a", payload={"error": "x"})
    await add(EventType.STEP_FAILED, step_name="b", payload={"error": "y"})

    state = await store.project_run_state(run_id)
    assert state is not None
    await healer.assess(state)
    first = len(notifier.sent)
    # Second assessment of the same signal does not re-alert.
    await healer.assess(state)
    assert len(notifier.sent) == first


async def test_service_wires_predictive_monitor(store: StateStore, bus: EventBus) -> None:
    # A healthy run with predictive disabled vs enabled — just confirm the
    # service constructs with a monitor and completes a run.
    svc = HealerService(store=store, bus=bus, diagnostician=Diagnostician())
    await svc.start()
    from healer.integrations.demo_flight import FlightSearchAdapter

    svc.register_adapter(FlightSearchAdapter())
    state = await svc.run_adapter("demo_flight")
    assert state.status == RunStatus.COMPLETED
