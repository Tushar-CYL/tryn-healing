"""Runnable Phase 1 core demo (no external services, no LLM).

Mirrors the OpenClaw flight-search story: a 4-step "cheapest flight CCU→BLR"
pipeline where step 2 ("query_providers") fails the first time (simulated
rate-limit). A toy heal hook supplies a backoff patch; the orchestrator rewinds
to the last checkpoint and resumes, completing the run.

Run:  python scripts/run_core_demo.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

# Make ``src`` importable when run directly from the repo root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from healer.event_bus import EventBus  # noqa: E402
from healer.models import Pipeline, PipelineStep, RunState  # noqa: E402
from healer.orchestrator import Orchestrator, StepFailed  # noqa: E402
from healer.state_store import StateStore  # noqa: E402


def build_pipeline() -> Pipeline:
    return Pipeline(
        name="cheapest-flight-CCU-BLR",
        steps=[
            PipelineStep(name="parse_request"),
            PipelineStep(name="query_providers"),
            PipelineStep(name="rank_results"),
            PipelineStep(name="return_cheapest"),
        ],
    )


class FlightExecutor:
    """Toy executor: query_providers fails once (simulated rate-limit)."""

    def __init__(self) -> None:
        self._failed_once = False

    async def __call__(self, step: PipelineStep, context: dict[str, Any]) -> dict[str, Any]:
        await asyncio.sleep(0.05)  # pretend to do work
        if step.name == "query_providers" and not self._failed_once:
            self._failed_once = True
            raise StepFailed("provider API 429 rate-limited", kind="rate_limit")
        if step.name == "return_cheapest":
            return {"cheapest_fare_inr": 4213}
        return {f"{step.name}_ok": True}


async def heal_hook(state: RunState, _orch: Orchestrator) -> dict[str, Any] | None:
    """Stand-in for the future diagnostician+healer: backoff on rate-limits."""

    if state.last_error and "rate" in state.last_error.lower():
        print(f"  [healer] diagnosed transient rate-limit on '{state.failed_step}' "
              f"→ applying backoff and resuming")
        return {"retry_backoff_s": 2}
    return None


async def main() -> None:
    store = StateStore("sqlite+aiosqlite:///:memory:")
    await store.init_models()
    bus = EventBus(maxsize=500)

    async def printer() -> None:
        async with bus.subscribe() as sub:
            async for ev in sub:
                tag = f"  · {ev.type.value}"
                if ev.step_name:
                    tag += f" [{ev.step_name}]"
                print(tag)
                if ev.type.value in ("run_completed", "run_failed"):
                    return

    orch = Orchestrator(store, bus, max_heal_attempts=3, heal_hook=heal_hook)
    run_id = await orch.create_run(build_pipeline(), context={"from": "CCU", "to": "BLR"})
    print(f"Created run {run_id} for 'cheapest flight CCU→BLR'\n")

    listener = asyncio.create_task(printer())
    final = await orch.run(run_id, FlightExecutor())
    await asyncio.wait_for(listener, timeout=2)

    print(f"\nFinal status : {final.status.value}")
    print(f"Heal attempts: {final.heal_attempts}")
    print(f"Result       : {final.context.get('cheapest_fare_inr')} INR")
    await bus.close()
    await store.dispose()


if __name__ == "__main__":
    asyncio.run(main())
