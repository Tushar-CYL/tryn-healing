"""Integration-layer tests (P3): adapters, the HealerService runtime, and the
reporting webhook — all driven directly, no HTTP required."""

from __future__ import annotations

from typing import Any

from healer.event_bus import EventBus
from healer.integrations.base import StepEventIn
from healer.integrations.demo_flight import FlightSearchAdapter
from healer.models import EventType, RunState, RunStatus
from healer.runtime import HealerService
from healer.state_store import StateStore


def _svc(store: StateStore, bus: EventBus, heal_hook=None) -> HealerService:
    return HealerService(store=store, bus=bus, heal_hook=heal_hook)


def test_demo_adapter_pipeline_shape() -> None:
    pipeline = FlightSearchAdapter().build_pipeline()
    assert pipeline.name == "cheapest-flight-CCU-BLR"
    assert [s.name for s in pipeline.steps] == [
        "parse_request",
        "query_providers",
        "rank_results",
        "return_cheapest",
    ]


async def test_service_run_adapter_fails_without_heal(store: StateStore, bus: EventBus) -> None:
    svc = _svc(store, bus)
    await svc.start()
    svc.register_adapter(FlightSearchAdapter())

    state = await svc.run_adapter("demo_flight", {"from": "CCU", "to": "BLR"})

    assert state.status == RunStatus.FAILED
    assert state.failed_step == "query_providers"


async def test_service_run_adapter_heals_and_completes(
    store: StateStore, bus: EventBus
) -> None:
    async def heal(_state: RunState, _orch) -> dict[str, Any]:
        return {"healed": True}

    svc = _svc(store, bus, heal_hook=heal)
    await svc.start()
    svc.register_adapter(FlightSearchAdapter())

    state = await svc.run_adapter("demo_flight")

    assert state.status == RunStatus.COMPLETED
    assert state.heal_attempts == 1
    assert state.context.get("cheapest_fare_inr") == 4213
    assert state.context.get("healed") is True


async def test_unknown_adapter_raises(store: StateStore, bus: EventBus) -> None:
    svc = _svc(store, bus)
    await svc.start()
    try:
        await svc.run_adapter("does_not_exist")
        raise AssertionError("expected KeyError")
    except KeyError:
        pass


async def test_ingest_event_persists_and_is_idempotent(
    store: StateStore, bus: EventBus
) -> None:
    svc = _svc(store, bus)
    await svc.start()

    ev_in = StepEventIn(
        run_id="ext_run_1",
        type=EventType.STEP_FAILED,
        step_name="charge_card",
        payload={"error": "gateway timeout"},
        idempotency_key="ext_run_1:charge_card:fail",
    )
    a = await svc.ingest_event(ev_in)
    b = await svc.ingest_event(ev_in)  # duplicate delivery

    assert a.seq == b.seq  # idempotent: same event, no duplicate
    events = await svc.get_events("ext_run_1")
    assert len(events) == 1
    assert events[0].step_name == "charge_card"


async def test_list_and_get_run(store: StateStore, bus: EventBus) -> None:
    svc = _svc(store, bus)
    await svc.start()
    svc.register_adapter(FlightSearchAdapter())

    run_id = await svc.create_adapter_run("demo_flight")
    assert run_id in await svc.list_runs()

    state = await svc.get_run(run_id)
    assert state is not None
    assert state.pipeline_name == "cheapest-flight-CCU-BLR"
    assert await svc.get_run("nope") is None
