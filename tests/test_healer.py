"""Healer loop tests (P6): the full detect→diagnose→guard→heal→resume loop,
plus escalation paths. Uses the rule fast-path so no LLM is needed."""

from __future__ import annotations

from typing import Any

from healer.agents.diagnostician import Diagnostician
from healer.agents.healer import Healer
from healer.agents.healer.planner import HEAL_KEY
from healer.event_bus import EventBus
from healer.integrations.base import Adapter
from healer.integrations.demo_flight import FlightSearchAdapter
from healer.llm.contracts import FixType
from healer.models import Event, EventType, Pipeline, PipelineStep, RunStatus
from healer.orchestrator import StepFailed
from healer.policy import Guardrails, HealPolicy
from healer.runtime import HealerService
from healer.state_store import StateStore


class _AlwaysFailingAdapter(Adapter):
    """Adapter whose second step always fails with a rate-limit error."""

    name = "always_fail"

    def build_pipeline(self) -> Pipeline:
        return Pipeline(
            name="always-fail",
            steps=[PipelineStep(name="a"), PipelineStep(name="b")],
        )

    def build_executor(self):
        async def executor(step: PipelineStep, context: dict[str, Any]) -> dict[str, Any]:
            if step.name == "b":
                raise StepFailed("429 rate limited", kind="rate_limit")
            return {f"{step.name}_ok": True}

        return executor


async def test_full_heal_loop_completes_demo(store: StateStore, bus: EventBus) -> None:
    # No LLM provider: the rate-limit failure is handled by the rule fast path.
    svc = HealerService(store=store, bus=bus, diagnostician=Diagnostician())
    await svc.start()
    svc.register_adapter(FlightSearchAdapter())

    state = await svc.run_adapter("demo_flight")

    assert state.status == RunStatus.COMPLETED
    assert state.heal_attempts == 1
    assert state.context.get("cheapest_fare_inr") == 4213
    # The healer injected its fix metadata under the reserved key.
    assert HEAL_KEY in state.context
    assert state.context[HEAL_KEY]["fix_type"] == FixType.RETRY_WITH_BACKOFF.value

    # A diagnosis was recorded for audit.
    events = await svc.get_events(state.run_id)
    diagnosed = [e for e in events if e.type == EventType.HEAL_DIAGNOSED]
    assert len(diagnosed) == 1
    assert diagnosed[0].payload["approved"] is True
    assert diagnosed[0].payload["tier"] == "rule"


async def test_anti_loop_escalates_repeated_failure(store: StateStore, bus: EventBus) -> None:
    # Step always fails; the same fix must not be retried forever.
    svc = HealerService(
        store=store,
        bus=bus,
        diagnostician=Diagnostician(),
        guardrails=Guardrails(HealPolicy(max_attempts_per_fix_type=1)),
    )
    await svc.start()
    svc.register_adapter(_AlwaysFailingAdapter())

    state = await svc.run_adapter("always_fail")

    assert state.status == RunStatus.FAILED
    # First cycle applied the fix; when the step failed again, auto-rollback
    # reverted it and escalated (rather than re-applying the same fix forever).
    events = await svc.get_events(state.run_id)
    types = [e.type for e in events]
    assert EventType.HEAL_APPLIED in types
    assert EventType.HEAL_ROLLBACK in types


async def test_suggest_only_policy_escalates_without_applying(
    store: StateStore, bus: EventBus
) -> None:
    # auto_apply disabled -> even a confident rule fix is escalated (not applied).
    svc = HealerService(
        store=store,
        bus=bus,
        diagnostician=Diagnostician(),
        guardrails=Guardrails(HealPolicy(auto_apply=False)),
    )
    await svc.start()
    svc.register_adapter(FlightSearchAdapter())

    state = await svc.run_adapter("demo_flight")

    assert state.status == RunStatus.FAILED
    assert state.failed_step == "query_providers"
    events = await svc.get_events(state.run_id)
    diagnosed = [e for e in events if e.type == EventType.HEAL_DIAGNOSED]
    assert diagnosed and diagnosed[0].payload["approved"] is False


async def test_healer_heal_returns_approved_decision(store: StateStore) -> None:
    # Seed a run's events that reduce to a rate-limit failure, then heal directly.
    run_id = "run_direct"
    seed = [
        Event(
            run_id=run_id,
            type=EventType.RUN_CREATED,
            idempotency_key=f"{run_id}:c",
            payload={"pipeline_id": "p", "pipeline_name": "n", "total_steps": 1},
        ),
        Event(run_id=run_id, type=EventType.RUN_STARTED, idempotency_key=f"{run_id}:s"),
        Event(
            run_id=run_id,
            type=EventType.STEP_STARTED,
            step_name="q",
            idempotency_key=f"{run_id}:q:start",
            payload={"step_index": 0},
        ),
        Event(
            run_id=run_id,
            type=EventType.STEP_FAILED,
            step_name="q",
            idempotency_key=f"{run_id}:q:fail",
            payload={"step_index": 0, "error": "429 rate limited", "kind": "rate_limit"},
        ),
    ]
    for ev in seed:
        await store.append_event(ev)

    state = await store.project_run_state(run_id)
    assert state is not None and state.status == RunStatus.HEAL_PENDING

    healer = Healer(store, Diagnostician())
    decision = await healer.heal(state)

    assert decision.approved
    assert decision.diagnosis is not None
    assert decision.diagnosis.fix_type is FixType.RETRY_WITH_BACKOFF
    assert decision.tier == "rule"
    assert decision.patch is not None and HEAL_KEY in decision.patch
