"""Run and step context managers for explicit pipeline reporting.

    with tryn.run("nightly-etl") as r:
        with r.step("extract"):
            ...                      # reports started -> succeeded/failed
        with r.step("transform"):
            ...
"""

from __future__ import annotations

import contextlib
import uuid
from typing import Any

from tryn.client import TrynClient, get_client


class Run:
    """A single pipeline run; emits step events to the Tryn server."""

    def __init__(self, run_id: str, client: TrynClient) -> None:
        self.run_id = run_id
        self._client = client
        self._started = False

    def start(self) -> None:
        if not self._started:
            self._client.report(
                self.run_id, "run_created", idempotency_key=f"{self.run_id}:created"
            )
            self._client.report(
                self.run_id, "run_started", idempotency_key=f"{self.run_id}:started"
            )
            self._started = True

    @contextlib.contextmanager
    def step(self, name: str, *, params: dict[str, Any] | None = None):
        """Report a step's start, then success or failure around the block."""

        self.start()
        self._client.report(
            self.run_id,
            "step_started",
            step_name=name,
            payload={"params": params or {}},
            idempotency_key=f"{self.run_id}:{name}:start",
        )
        try:
            yield
        except Exception as exc:  # noqa: BLE001 - report then re-raise
            self._client.report(
                self.run_id,
                "step_failed",
                step_name=name,
                payload={"error": str(exc), "error_type": type(exc).__name__},
                idempotency_key=f"{self.run_id}:{name}:fail",
            )
            raise
        else:
            self._client.report(
                self.run_id,
                "step_succeeded",
                step_name=name,
                idempotency_key=f"{self.run_id}:{name}:ok",
            )


@contextlib.contextmanager
def run(run_id: str | None = None, *, client: TrynClient | None = None):
    """Open a pipeline run context. Auto-generates a run id if omitted."""

    rid = run_id or f"run_{uuid.uuid4().hex[:12]}"
    r = Run(rid, client or get_client())
    r.start()
    try:
        yield r
    finally:
        r._client.report(rid, "run_completed", idempotency_key=f"{rid}:completed")
