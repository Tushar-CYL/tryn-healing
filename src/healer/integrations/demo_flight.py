"""Demo adapter: "cheapest flight Kolkata → Bengaluru".

A worked :class:`~healer.integrations.base.Adapter` mirroring the OpenClaw
story: a four-step search where the provider-query step fails the first time
(simulated HTTP 429 rate-limit). With a heal hook supplied, the orchestrator
rewinds to the last checkpoint and resumes — re-running only the failed step.

The failure is deterministic (fails exactly once per run) so the demo and tests
are reproducible.
"""

from __future__ import annotations

from typing import Any

from healer.integrations.base import Adapter
from healer.models import Pipeline, PipelineStep
from healer.orchestrator import StepExecutor, StepFailed


class _FlightExecutor:
    """Per-run executor; fails ``query_providers`` once then succeeds."""

    def __init__(self, *, fail_kind: str = "rate_limit") -> None:
        self._failed_once = False
        self._fail_kind = fail_kind

    async def __call__(self, step: PipelineStep, context: dict[str, Any]) -> dict[str, Any]:
        if step.name == "query_providers" and not self._failed_once:
            self._failed_once = True
            raise StepFailed("provider API responded 429 (rate limited)", kind=self._fail_kind)
        if step.name == "return_cheapest":
            return {"cheapest_fare_inr": 4213, "airline": "DemoAir"}
        return {f"{step.name}_ok": True}


class FlightSearchAdapter(Adapter):
    """Drives the demo flight-search pipeline."""

    name = "demo_flight"

    def __init__(self, *, fail_kind: str = "rate_limit") -> None:
        self._fail_kind = fail_kind

    def build_pipeline(self) -> Pipeline:
        return Pipeline(
            name="cheapest-flight-CCU-BLR",
            steps=[
                PipelineStep(name="parse_request", params={"from": "CCU", "to": "BLR"}),
                PipelineStep(name="query_providers"),
                PipelineStep(name="rank_results"),
                PipelineStep(name="return_cheapest"),
            ],
        )

    def build_executor(self) -> StepExecutor:
        return _FlightExecutor(fail_kind=self._fail_kind)
