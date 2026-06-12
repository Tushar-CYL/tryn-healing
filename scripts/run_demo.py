"""End-to-end self-healing demo (P9).

Runs the full loop on the flight-search pipeline with NO external services and
NO API key — the rate-limit failure is resolved by the diagnostician's free
rule tier, gated by guardrails, applied, and the run resumes from its checkpoint.

It then prints the event timeline, the guardrail decision, an analytics summary
(success rate, MTTR, tier usage) and a tamper-evident audit trail — i.e. the
whole product story in one script.

Run:  python scripts/run_demo.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from healer.agents.diagnostician import Diagnostician  # noqa: E402
from healer.analytics import compute_metrics  # noqa: E402
from healer.config import Settings  # noqa: E402
from healer.event_bus import EventBus  # noqa: E402
from healer.integrations.demo_flight import FlightSearchAdapter  # noqa: E402
from healer.knowledge import InMemoryKnowledgeBase  # noqa: E402
from healer.models import EventType  # noqa: E402
from healer.runtime import HealerService  # noqa: E402
from healer.security import AuditLog  # noqa: E402
from healer.state_store import StateStore  # noqa: E402


def _hr(title: str) -> None:
    print(f"\n{'=' * 64}\n{title}\n{'=' * 64}")


async def main() -> None:
    # Wire the full stack: shared store + bus, a learning KB behind the
    # diagnostician, and the healer auto-bound by passing a diagnostician.
    # Use the "none" exporter so OpenTelemetry spans don't clutter the demo
    # output (tracing is exercised by the test suite instead).
    settings = Settings(otel_exporter="none")
    store = StateStore("sqlite+aiosqlite:///:memory:")
    await store.init_models()
    bus = EventBus(maxsize=500)
    kb = InMemoryKnowledgeBase()
    diagnostician = Diagnostician(cache=kb)

    service = HealerService(settings, store=store, bus=bus, diagnostician=diagnostician)
    await service.start()
    service.register_adapter(FlightSearchAdapter())

    _hr("1. Running pipeline: cheapest flight CCU -> BLR")
    print("   (step 2 'query_providers' will fail once with a simulated 429)")
    state = await service.run_adapter("demo_flight", {"from": "CCU", "to": "BLR"})

    _hr("2. Event timeline")
    events = await service.get_events(state.run_id)
    for ev in events:
        tag = f"   #{ev.seq:<2} {ev.type.value}"
        if ev.step_name:
            tag += f" [{ev.step_name}]"
        if ev.type == EventType.HEAL_DIAGNOSED:
            tag += (
                f"  -> fix={ev.payload.get('fix_type')} "
                f"tier={ev.payload.get('tier')} approved={ev.payload.get('approved')}"
            )
        print(tag)

    _hr("3. Outcome")
    print(f"   status        : {state.status.value}")
    print(f"   heal attempts : {state.heal_attempts}")
    print(f"   result        : {state.context.get('cheapest_fare_inr')} INR "
          f"on {state.context.get('airline')}")

    _hr("4. Analytics")
    metrics = compute_metrics([events])
    print(f"   heal success rate : {metrics.heal_success_rate:.0%}")
    print(f"   false-heal rate   : {metrics.false_heal_rate:.0%}")
    print(f"   MTTR (s)          : {metrics.mttr_seconds:.3f}")
    print(f"   diagnosis tiers   : {metrics.tier_counts}  (rule = free, no LLM)")

    _hr("5. Tamper-evident audit trail")
    audit = AuditLog()
    for ev in events:
        if ev.type in (EventType.HEAL_DIAGNOSED, EventType.HEAL_APPLIED, EventType.RUN_RESUMED):
            audit.record(
                actor="healer-agent",
                action=ev.type.value,
                run_id=ev.run_id,
                details=ev.payload,
            )
    for entry in audit.entries():
        print(f"   #{entry.seq} {entry.action:<16} hash={entry.entry_hash[:12]}…")
    print(f"   chain verified    : {audit.verify()}")

    # Second identical run to demonstrate the knowledge base learning (the rule
    # tier already handles this kind, but the KB now holds the incident too).
    print(f"\n   knowledge base now holds {len(kb)} learned incident(s).")

    await bus.close()
    await store.dispose()
    _hr("Done — failure detected, diagnosed, healed, and resumed automatically.")


if __name__ == "__main__":
    asyncio.run(main())
