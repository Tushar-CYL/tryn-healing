"""Orchestrator tests: happy path, failure→heal, resume, crash recovery,
circuit breaker, and concurrency safety."""

from __future__ import annotations

import asyncio
from typing import Any

from healer.event_bus import EventBus
from healer.models import EventType, PipelineStep, RunStatus
from healer.orchestrator import Orchestrator, StepFailed
from healer.state_store import StateStore

from .conftest import demo_pipeline


class CountingExecutor:
    """Records executed steps and can be told to fail step N a number of times."""

    def __init__(self, fail_step: str | None = None, fail_times: int = 0) -> None:
        self.calls: list[str] = []
        self.fail_step = fail_step
        self.fail_times = fail_times

    async def __call__(self, step: PipelineStep, context: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(step.name)
        if step.name == self.fail_step and self.fail_times > 0:
            self.fail_times -= 1
            raise StepFailed(f"{step.name} transient failure", kind="rate_limit")
        return {f"{step.name}_done": True}


async def test_happy_path_completes(store: StateStore) -> None:
    orch = Orchestrator(store)
    run_id = await orch.create_run(demo_pipeline(), context={"from": "CCU"})
    ex = CountingExecutor()
    state = await orch.run(run_id, ex)
    assert state.status == RunStatus.COMPLETED
    assert ex.calls == ["parse_request", "query_providers", "rank_results", "return_cheapest"]


async def test_failure_without_heal_goes_failed(store: StateStore) -> None:
    # Default no-op heal hook declines -> run fails (no infinite loop).
    orch = Orchestrator(store)
    run_id = await orch.create_run(demo_pipeline())
    ex = CountingExecutor(fail_step="query_providers", fail_times=1)
    state = await orch.run(run_id, ex)
    assert state.status == RunStatus.FAILED
    assert state.failed_step == "query_providers"


async def test_heal_hook_resumes_from_checkpoint(store: StateStore) -> None:
    # Heal hook supplies a patch; the run rewinds to the last checkpoint and
    # continues. The failing step (index 1) is retried, earlier steps are NOT.
    async def heal(state, _orch):
        return {"patched": True}

    orch = Orchestrator(store, heal_hook=heal)
    run_id = await orch.create_run(demo_pipeline())
    ex = CountingExecutor(fail_step="query_providers", fail_times=1)
    state = await orch.run(run_id, ex)

    assert state.status == RunStatus.COMPLETED
    # parse_request ran once; query_providers ran twice (fail then succeed).
    assert ex.calls.count("parse_request") == 1
    assert ex.calls.count("query_providers") == 2
    assert state.context.get("patched") is True


async def test_circuit_breaker_caps_heal_attempts(store: StateStore) -> None:
    # Step keeps failing; heal always offers a patch. Breaker must stop at the cap.
    async def heal(state, _orch):
        return {"try": state.heal_attempts}

    orch = Orchestrator(store, max_heal_attempts=2, heal_hook=heal)
    run_id = await orch.create_run(demo_pipeline())
    ex = CountingExecutor(fail_step="rank_results", fail_times=99)
    state = await orch.run(run_id, ex)

    assert state.status == RunStatus.FAILED
    assert state.heal_attempts == 2  # exactly the cap, not unbounded


async def test_crash_recovery_replays_and_no_double_apply(store: StateStore) -> None:
    # Simulate a crash: build state with orchestrator A, then a fresh
    # orchestrator B (new process) recovers purely from the event store.
    pipeline = demo_pipeline()
    orch_a = Orchestrator(store)
    run_id = await orch_a.create_run(pipeline)
    ex_a = CountingExecutor(fail_step="rank_results", fail_times=1)
    state_a = await orch_a.run(run_id, ex_a)
    # The default hook declines a fix, so the run terminates as FAILED.
    assert state_a.status == RunStatus.FAILED

    # "Restart": new orchestrator, re-attach pipeline, rebuild state by replay.
    orch_b = Orchestrator(store)
    orch_b.register_pipeline(run_id, pipeline)
    recovered = await orch_b.get_state(run_id)
    assert recovered is not None
    assert recovered.status == RunStatus.FAILED
    # Completed steps before the failure are intact and not re-run on inspection.
    assert recovered.step_statuses["parse_request"].value == "succeeded"
    assert recovered.step_statuses["query_providers"].value == "succeeded"


async def test_events_emitted_to_bus(store: StateStore) -> None:
    bus = EventBus(maxsize=200)
    received: list[EventType] = []
    orch = Orchestrator(store, bus)

    # Subscribe *before* any event is emitted so none are missed (no race).
    async with bus.subscribe() as sub:
        async def consume() -> None:
            async for ev in sub:
                received.append(ev.type)
                if ev.type == EventType.RUN_COMPLETED:
                    return

        task = asyncio.create_task(consume())
        run_id = await orch.create_run(demo_pipeline())
        await orch.run(run_id, CountingExecutor())
        await asyncio.wait_for(task, timeout=2)

    await bus.close()
    assert EventType.RUN_CREATED in received
    assert EventType.RUN_COMPLETED in received


async def test_per_run_lock_serializes_concurrent_drivers(store: StateStore) -> None:
    # Two concurrent run() calls on the same run must not interleave; the lock
    # serializes them and the pipeline still completes exactly once.
    orch = Orchestrator(store)
    run_id = await orch.create_run(demo_pipeline())
    ex = CountingExecutor()
    results = await asyncio.gather(orch.run(run_id, ex), orch.run(run_id, ex))
    assert all(r.status == RunStatus.COMPLETED for r in results)
    # Each step succeeded exactly once despite two concurrent drivers.
    for name in ["parse_request", "query_providers", "rank_results", "return_cheapest"]:
        assert ex.calls.count(name) == 1
