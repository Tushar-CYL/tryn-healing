"""Orchestrator — the pipeline state machine.

The orchestrator turns a static :class:`~healer.models.Pipeline` into a running,
durable, resumable run. It is the part of the system that must never corrupt
state, so it is built around the event store: it *decides*, records an immutable
event, then derives the next state by replay. Nothing here mutates shared state
in place.

Responsibilities (Phase 1)
--------------------------
* Create a run and emit ``RUN_CREATED``.
* Execute steps in order, emitting ``STEP_STARTED`` / ``STEP_SUCCEEDED`` and
  saving a **checkpoint** after each success.
* On a step error, emit ``STEP_FAILED`` and move the run to ``HEAL_PENDING`` —
  it never crashes the orchestrator loop. The actual diagnosis/fix is supplied
  by a pluggable heal hook (built in later phases); Phase 1 ships a no-op hook.
* **Resume**: rewind to the last checkpoint and continue, optionally applying a
  context patch produced by healing — proving exact resume-from-checkpoint and
  crash recovery.

Concurrency safety: a **per-run lock** guarantees two callers can never drive
the same run simultaneously (no double-apply, no interleaved transitions).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from healer.event_bus import EventBus
from healer.models import (
    Checkpoint,
    Event,
    EventType,
    Pipeline,
    PipelineStep,
    RunState,
    RunStatus,
    new_id,
)
from healer.observability import current_trace_id, pipeline_run_span, step_span
from healer.observability.spans import record_exception
from healer.state_store import StateStore


class StepFailed(Exception):
    """Raised by a step executor to signal a recoverable step failure."""

    def __init__(self, message: str, *, kind: str = "error", retryable: bool = True) -> None:
        super().__init__(message)
        self.kind = kind
        self.retryable = retryable


class StepExecutor(Protocol):
    """Runs a single step. Returns context updates, or raises :class:`StepFailed`."""

    async def __call__(self, step: PipelineStep, context: dict[str, Any]) -> dict[str, Any]: ...


# A heal hook inspects a failed run and returns either a context patch to apply
# on resume, or ``None`` to give up. Later phases (diagnostician + healer) supply
# a real implementation; Phase 1 uses a no-op that always declines.
HealHook = Callable[[RunState, "Orchestrator"], Awaitable[dict[str, Any] | None]]


async def _no_heal(_state: RunState, _orch: Orchestrator) -> dict[str, Any] | None:
    return None


# A monitor is called with a run_id after each step checkpoint, so a degrading
# run can be assessed (and pre-emptively healed) before a hard failure.
MonitorHook = Callable[[str], Awaitable[None]]


class Orchestrator:
    """Durable, resumable pipeline executor."""

    def __init__(
        self,
        store: StateStore,
        bus: EventBus | None = None,
        *,
        max_heal_attempts: int = 3,
        heal_hook: HealHook = _no_heal,
        monitor: MonitorHook | None = None,
    ) -> None:
        self._store = store
        self._bus = bus
        self._max_heal_attempts = max_heal_attempts
        self._heal_hook = heal_hook
        self._monitor = monitor
        self._locks: dict[str, asyncio.Lock] = {}
        self._locks_guard = asyncio.Lock()
        self._pipelines: dict[str, Pipeline] = {}

    # ------------------------------------------------------------------ #
    # Locking
    # ------------------------------------------------------------------ #
    async def _lock_for(self, run_id: str) -> asyncio.Lock:
        async with self._locks_guard:
            return self._locks.setdefault(run_id, asyncio.Lock())

    # ------------------------------------------------------------------ #
    # Event emission
    # ------------------------------------------------------------------ #
    async def _emit(
        self,
        run_id: str,
        type_: EventType,
        *,
        idempotency_key: str,
        step_name: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> Event:
        ev = Event(
            run_id=run_id,
            type=type_,
            step_name=step_name,
            payload=payload or {},
            idempotency_key=idempotency_key,
            trace_id=current_trace_id(),
        )
        stored = await self._store.append_event(ev)
        if self._bus is not None:
            # Best-effort publish; backpressure is the bus's concern, not ours.
            await self._bus.publish(stored)
        return stored

    # ------------------------------------------------------------------ #
    # Run creation
    # ------------------------------------------------------------------ #
    async def create_run(
        self, pipeline: Pipeline, context: dict[str, Any] | None = None
    ) -> str:
        """Create a new run for ``pipeline`` and return its run id."""

        run_id = new_id("run")
        self._pipelines[run_id] = pipeline
        await self._emit(
            run_id,
            EventType.RUN_CREATED,
            idempotency_key=f"{run_id}:created",
            payload={
                "pipeline_id": pipeline.pipeline_id,
                "pipeline_name": pipeline.name,
                "total_steps": len(pipeline.steps),
                "steps": [s.name for s in pipeline.steps],
                "context": context or {},
            },
        )
        # Seed the initial context as the step-0 checkpoint so resume has an
        # anchor even if the very first step fails.
        await self._store.save_checkpoint(
            Checkpoint(run_id=run_id, step_index=0, context=dict(context or {}))
        )
        return run_id

    # ------------------------------------------------------------------ #
    # Execution
    # ------------------------------------------------------------------ #
    async def run(self, run_id: str, executor: StepExecutor) -> RunState:
        """Drive a run to a terminal or heal-pending state.

        Safe to call repeatedly: it always starts from the current projected
        position, so calling ``run`` again after a heal resumes correctly.
        """

        lock = await self._lock_for(run_id)
        async with lock:
            return await self._drive(run_id, executor)

    async def _drive(self, run_id: str, executor: StepExecutor) -> RunState:
        pipeline = self._pipelines[run_id]
        state = await self._require_state(run_id)

        with pipeline_run_span(run_id, pipeline.name):
            if state.status in (RunStatus.PENDING, RunStatus.RESUMING):
                await self._emit(
                    run_id,
                    EventType.RUN_STARTED,
                    idempotency_key=f"{run_id}:started:{state.last_seq}",
                )

            idx = state.current_step_index
            context = dict(state.context)

            while idx < len(pipeline.steps):
                step = pipeline.steps[idx]
                with step_span(run_id, step.name, idx) as span:
                    await self._emit(
                        run_id,
                        EventType.STEP_STARTED,
                        idempotency_key=f"{run_id}:step:{idx}:start",
                        step_name=step.name,
                        payload={"step_index": idx},
                    )
                    try:
                        updates = await executor(step, context)
                    except StepFailed as exc:
                        record_exception(span, exc)
                        attempts = (await self._require_state(run_id)).heal_attempts
                        await self._emit(
                            run_id,
                            EventType.STEP_FAILED,
                            idempotency_key=f"{run_id}:step:{idx}:fail:{attempts}",
                            step_name=step.name,
                            payload={"step_index": idx, "error": str(exc), "kind": exc.kind},
                        )
                        return await self._handle_failure(run_id, executor)

                    context.update(updates or {})
                    await self._emit(
                        run_id,
                        EventType.STEP_SUCCEEDED,
                        idempotency_key=f"{run_id}:step:{idx}:ok",
                        step_name=step.name,
                        payload={"step_index": idx},
                    )
                # Durable checkpoint *after* success: resume continues from here.
                await self._store.save_checkpoint(
                    Checkpoint(run_id=run_id, step_index=idx + 1, context=dict(context))
                )
                await self._emit(
                    run_id,
                    EventType.CHECKPOINT_SAVED,
                    idempotency_key=f"{run_id}:ckpt:{idx + 1}",
                    payload={"step_index": idx + 1, "context": dict(context)},
                )
                # PREDICTIVE: let a monitor inspect progress between steps so a
                # degrading run can be flagged/healed before it hard-fails.
                if self._monitor is not None:
                    await self._monitor(run_id)
                idx += 1

            await self._emit(
                run_id,
                EventType.RUN_COMPLETED,
                idempotency_key=f"{run_id}:completed",
            )
            return await self._require_state(run_id)

    # ------------------------------------------------------------------ #
    # Failure handling / healing (Phase 1 = hook + circuit breaker)
    # ------------------------------------------------------------------ #
    async def _handle_failure(self, run_id: str, executor: StepExecutor) -> RunState:
        state = await self._require_state(run_id)

        if state.heal_attempts >= self._max_heal_attempts:
            # Circuit breaker: stop trying, escalate to a terminal failure.
            await self._emit(
                run_id,
                EventType.RUN_FAILED,
                idempotency_key=f"{run_id}:failed",
                payload={"reason": "max_heal_attempts_exhausted"},
            )
            return await self._require_state(run_id)

        await self._emit(
            run_id,
            EventType.HEAL_REQUESTED,
            idempotency_key=f"{run_id}:heal:{state.heal_attempts}:request",
            payload={"failed_step": state.failed_step, "error": state.last_error},
        )

        patch = await self._heal_hook(await self._require_state(run_id), self)
        if patch is None:
            await self._emit(
                run_id,
                EventType.RUN_FAILED,
                idempotency_key=f"{run_id}:failed",
                payload={"reason": "no_fix_available"},
            )
            return await self._require_state(run_id)

        await self._emit(
            run_id,
            EventType.HEAL_APPLIED,
            idempotency_key=f"{run_id}:heal:{state.heal_attempts}:applied",
            payload={"context": patch},
        )
        return await self._resume(run_id, executor)

    async def _resume(self, run_id: str, executor: StepExecutor) -> RunState:
        """Rewind to the last checkpoint and continue execution."""

        ckpt = await self._store.get_latest_checkpoint(run_id)
        resume_index = ckpt.step_index if ckpt else 0
        attempts = (await self._require_state(run_id)).heal_attempts
        await self._emit(
            run_id,
            EventType.RUN_RESUMED,
            idempotency_key=f"{run_id}:resume:{resume_index}:{attempts}",
            payload={"step_index": resume_index},
        )
        return await self._drive(run_id, executor)

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #
    async def get_state(self, run_id: str) -> RunState | None:
        return await self._store.project_run_state(run_id)

    async def _require_state(self, run_id: str) -> RunState:
        state = await self._store.project_run_state(run_id)
        if state is None:
            raise KeyError(f"unknown run {run_id!r}")
        return state

    def register_pipeline(self, run_id: str, pipeline: Pipeline) -> None:
        """Re-attach a pipeline definition to a run (needed after a restart)."""

        self._pipelines[run_id] = pipeline
