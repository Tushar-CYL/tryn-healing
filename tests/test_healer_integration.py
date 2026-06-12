"""Integration tests (P8 wiring): audit log + notifications through the live
HealerService heal loop."""

from __future__ import annotations

from healer.agents.diagnostician import Diagnostician
from healer.event_bus import EventBus
from healer.integrations.demo_flight import FlightSearchAdapter
from healer.models import RunStatus
from healer.notifications import CollectingNotifier, NotificationLevel
from healer.policy import Guardrails, HealPolicy
from healer.runtime import HealerService
from healer.state_store import StateStore


async def test_heal_writes_verified_audit_and_info_notification(
    store: StateStore, bus: EventBus
) -> None:
    notifier = CollectingNotifier()
    svc = HealerService(
        store=store, bus=bus, diagnostician=Diagnostician(), notifier=notifier
    )
    await svc.start()
    svc.register_adapter(FlightSearchAdapter())

    state = await svc.run_adapter("demo_flight")
    assert state.status == RunStatus.COMPLETED

    # Audit log captured the approved heal and the chain verifies. (Predictive
    # monitoring may add extra 'degradation_detected' entries, so assert by kind.)
    entries = svc.audit.entries(state.run_id)
    assert any(e.action == "heal_approved" for e in entries)
    assert svc.audit.verify() is True

    # An INFO notification was sent for the auto-heal.
    info = [n for n in notifier.sent if n.level is NotificationLevel.INFO]
    assert len(info) == 1
    assert info[0].run_id == state.run_id


async def test_escalation_writes_audit_and_critical_notification(
    store: StateStore, bus: EventBus
) -> None:
    notifier = CollectingNotifier()
    svc = HealerService(
        store=store,
        bus=bus,
        diagnostician=Diagnostician(),
        guardrails=Guardrails(HealPolicy(auto_apply=False)),  # force escalation
        notifier=notifier,
    )
    await svc.start()
    svc.register_adapter(FlightSearchAdapter())

    state = await svc.run_adapter("demo_flight")
    assert state.status == RunStatus.FAILED

    entries = svc.audit.entries(state.run_id)
    assert entries and entries[0].action == "heal_escalated"
    assert svc.audit.verify() is True

    assert notifier.sent and notifier.sent[0].level is NotificationLevel.CRITICAL


async def test_audit_details_are_redacted(store: StateStore, bus: EventBus) -> None:
    # The audit log redacts secrets in details; here we just confirm the audit
    # is populated and intact after a real heal (redaction unit-tested elsewhere).
    svc = HealerService(store=store, bus=bus, diagnostician=Diagnostician())
    await svc.start()
    svc.register_adapter(FlightSearchAdapter())
    await svc.run_adapter("demo_flight")
    assert svc.audit.verify() is True
    assert len(svc.audit.entries()) >= 1
