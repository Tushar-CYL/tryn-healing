"""Typed domain contracts (Pydantic v2).

Everything that crosses a boundary in the system is one of these models. Strict
typing here is a deliberate robustness choice: the orchestrator, state store,
event bus and (later) the agents all speak the same validated language, so bad
data fails closed at the edge instead of corrupting a pipeline run.

Key concepts
------------
* **Pipeline / PipelineStep** — the static definition of work to do.
* **Event** — an immutable, append-only fact about a run. Events are the source
  of truth; current state is a *projection* (replay) of them. Each event carries
  an ``idempotency_key`` so duplicates collapse to a single effect.
* **Checkpoint** — a durable snapshot of progress that ``resume`` rewinds to.
* **OutboxRecord** — an intended outbound side effect (e.g. a heal action),
  persisted *before* it is executed so a crash mid-action never double-applies.
* **RunState** — the derived projection used for decisions and the UI.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


def utcnow() -> datetime:
    """Timezone-aware UTC now (never use naive datetimes in the core)."""

    return datetime.now(UTC)


def new_id(prefix: str) -> str:
    """Short, collision-resistant, human-readable identifier."""

    return f"{prefix}_{uuid.uuid4().hex[:12]}"


# --------------------------------------------------------------------------- #
# Enumerations
# --------------------------------------------------------------------------- #
class RunStatus(StrEnum):
    """Lifecycle state of a whole pipeline run."""

    PENDING = "pending"
    RUNNING = "running"
    HEAL_PENDING = "heal_pending"  # a step failed; awaiting the healing loop
    HEALING = "healing"            # a heal action is being applied
    RESUMING = "resuming"          # rewound to a checkpoint, about to continue
    COMPLETED = "completed"
    FAILED = "failed"              # terminal: healing exhausted / aborted
    ABORTED = "aborted"            # terminal: stopped by an operator/policy


class StepStatus(StrEnum):
    """Lifecycle state of a single step within a run."""

    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


class EventType(StrEnum):
    """The append-only facts that can be recorded about a run."""

    RUN_CREATED = "run_created"
    RUN_STARTED = "run_started"
    STEP_STARTED = "step_started"
    STEP_SUCCEEDED = "step_succeeded"
    STEP_FAILED = "step_failed"
    CHECKPOINT_SAVED = "checkpoint_saved"
    HEAL_REQUESTED = "heal_requested"
    HEAL_DIAGNOSED = "heal_diagnosed"
    HEAL_APPLIED = "heal_applied"
    HEAL_ROLLBACK = "heal_rollback"  # a prior fix didn't help; reverted + escalated
    RUN_RESUMED = "run_resumed"
    RUN_COMPLETED = "run_completed"
    RUN_FAILED = "run_failed"
    RUN_ABORTED = "run_aborted"


class OutboxStatus(StrEnum):
    """Delivery state of an outbound side effect."""

    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"


# Allowed run-status transitions. The orchestrator validates every move against
# this table so illegal transitions are impossible (a core correctness pillar).
ALLOWED_RUN_TRANSITIONS: dict[RunStatus, frozenset[RunStatus]] = {
    RunStatus.PENDING: frozenset({RunStatus.RUNNING, RunStatus.ABORTED}),
    RunStatus.RUNNING: frozenset(
        {RunStatus.RUNNING, RunStatus.HEAL_PENDING, RunStatus.COMPLETED, RunStatus.ABORTED}
    ),
    RunStatus.HEAL_PENDING: frozenset({RunStatus.HEALING, RunStatus.FAILED, RunStatus.ABORTED}),
    RunStatus.HEALING: frozenset({RunStatus.RESUMING, RunStatus.HEAL_PENDING, RunStatus.FAILED}),
    RunStatus.RESUMING: frozenset({RunStatus.RUNNING, RunStatus.ABORTED}),
    RunStatus.COMPLETED: frozenset(),
    RunStatus.FAILED: frozenset(),
    RunStatus.ABORTED: frozenset(),
}


def is_terminal(status: RunStatus) -> bool:
    """True if no further transitions are allowed from ``status``."""

    return len(ALLOWED_RUN_TRANSITIONS[status]) == 0


# --------------------------------------------------------------------------- #
# Pipeline definition
# --------------------------------------------------------------------------- #
class PipelineStep(BaseModel):
    """One unit of work in a pipeline."""

    model_config = ConfigDict(frozen=True)

    name: str
    params: dict[str, Any] = Field(default_factory=dict)


class Pipeline(BaseModel):
    """A named, ordered sequence of steps that an application wants healed."""

    pipeline_id: str = Field(default_factory=lambda: new_id("pipe"))
    name: str
    steps: list[PipelineStep]

    def step_index(self, name: str) -> int:
        for i, step in enumerate(self.steps):
            if step.name == name:
                return i
        raise KeyError(f"step {name!r} not in pipeline {self.name!r}")


# --------------------------------------------------------------------------- #
# Event sourcing
# --------------------------------------------------------------------------- #
class Event(BaseModel):
    """An immutable fact about a run.

    ``seq`` is a per-run monotonic sequence assigned by the state store on
    append. ``idempotency_key`` makes appends safe to retry: re-appending the
    same logical fact is a no-op rather than a duplicate.
    """

    model_config = ConfigDict(frozen=True)

    event_id: str = Field(default_factory=lambda: new_id("evt"))
    run_id: str
    seq: int = Field(default=0, ge=0)  # assigned by the store on append
    type: EventType
    step_name: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str
    trace_id: str | None = None
    created_at: datetime = Field(default_factory=utcnow)


class Checkpoint(BaseModel):
    """A durable progress snapshot a run can be rewound to."""

    model_config = ConfigDict(frozen=True)

    run_id: str
    step_index: int = Field(ge=0)
    context: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utcnow)


class OutboxRecord(BaseModel):
    """An intended outbound side effect, persisted before execution.

    This is the transactional-outbox pattern: the orchestrator records *intent*
    in the same transaction as the state change, then a relay performs the
    action and marks it ``SENT``. If the process crashes between record and
    action, recovery re-reads pending records — the ``idempotency_key`` ensures
    the action applies exactly once.
    """

    id: str = Field(default_factory=lambda: new_id("obx"))
    run_id: str
    action_type: str
    payload: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str
    status: OutboxStatus = OutboxStatus.PENDING
    created_at: datetime = Field(default_factory=utcnow)


# --------------------------------------------------------------------------- #
# Projection (derived state)
# --------------------------------------------------------------------------- #
class RunState(BaseModel):
    """The current state of a run, derived by replaying its events.

    Never persisted as the source of truth — always rebuilt from events so a
    crash can recover by replay, and so the history is fully auditable.
    """

    run_id: str
    pipeline_id: str
    pipeline_name: str
    status: RunStatus = RunStatus.PENDING
    total_steps: int = 0
    steps: list[str] = Field(default_factory=list)  # ordered step names (structure)
    current_step_index: int = 0
    step_statuses: dict[str, StepStatus] = Field(default_factory=dict)
    failed_step: str | None = None
    last_error: str | None = None
    heal_attempts: int = 0
    context: dict[str, Any] = Field(default_factory=dict)
    last_checkpoint_index: int | None = None
    last_seq: int = 0
    updated_at: datetime = Field(default_factory=utcnow)

    @property
    def is_done(self) -> bool:
        return is_terminal(self.status)
