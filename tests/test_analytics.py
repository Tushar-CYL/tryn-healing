"""Analytics tests (P8): metrics computed from real run event histories."""

from __future__ import annotations

from healer.agents.diagnostician import Diagnostician
from healer.analytics import compute_metrics
from healer.event_bus import EventBus
from healer.integrations.demo_flight import FlightSearchAdapter
from healer.runtime import HealerService
from healer.state_store import StateStore


async def _healed_run_events(store: StateStore, bus: EventBus) -> list:
    svc = HealerService(store=store, bus=bus, diagnostician=Diagnostician())
    await svc.start()
    svc.register_adapter(FlightSearchAdapter())
    state = await svc.run_adapter("demo_flight")
    return await svc.get_events(state.run_id)


def test_empty_metrics() -> None:
    m = compute_metrics([])
    assert m.total_runs == 0
    assert m.heal_success_rate == 0.0
    assert m.false_heal_rate == 0.0


async def test_metrics_for_a_healed_run(store: StateStore, bus: EventBus) -> None:
    events = await _healed_run_events(store, bus)
    m = compute_metrics([events])

    assert m.total_runs == 1
    assert m.completed_runs == 1
    assert m.failed_runs == 0
    assert m.runs_with_heal == 1
    assert m.heals_applied == 1
    assert m.heal_success_rate == 1.0
    # The rate-limit was diagnosed by the free rule tier.
    assert m.tier_counts.get("rule", 0) >= 1
    # MTTR measured from failure to resume (small but non-negative).
    assert m.mttr_seconds is not None
    assert m.mttr_seconds >= 0.0


async def test_false_heal_rate_zero_on_clean_heal(store: StateStore, bus: EventBus) -> None:
    events = await _healed_run_events(store, bus)
    m = compute_metrics([events])
    # The single fix worked (run completed), so no false heals.
    assert m.false_heals == 0
    assert m.false_heal_rate == 0.0
