"""Integration adapters and the event-reporting contract.

There are two integration styles, both served here:

* **Driven adapters** (:class:`Adapter`) — the application describes its work as a
  :class:`~healer.models.Pipeline` plus a step executor, and the healer *runs*
  it, so checkpointing, failure detection and (later) auto-healing happen for
  free. The demo flight search uses this style.
* **Reporting webhooks** (:class:`StepEventIn`) — an application that runs its own
  pipeline *reports* step events to the healer over HTTP/MCP. The healer
  persists and observes them. (Healing of externally-driven runs builds on this
  in later phases.)

Both styles funnel into the same event-sourced store, so the rest of the system
(detector, diagnostician, healer, UI) is identical regardless of how an app
integrates.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel, Field

from healer.models import EventType, Pipeline
from healer.orchestrator import StepExecutor


class Adapter(ABC):
    """A driven integration: defines a pipeline and how to execute each step."""

    #: Stable, unique adapter name used to start runs (e.g. ``"demo_flight"``).
    name: str = "abstract"

    @abstractmethod
    def build_pipeline(self) -> Pipeline:
        """Return the pipeline definition for one run."""

    @abstractmethod
    def build_executor(self) -> StepExecutor:
        """Return a fresh step executor for one run.

        A *fresh* executor per run keeps any per-run state (retry counters,
        simulated failures) isolated between runs.
        """


class StepEventIn(BaseModel):
    """An externally-reported pipeline event (the reporting-webhook contract).

    ``idempotency_key`` is required and enforced by the store, so an app that
    retries a webhook delivery cannot create duplicate events.
    """

    run_id: str = Field(min_length=1)
    type: EventType
    step_name: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str = Field(min_length=1)
    trace_id: str | None = None
