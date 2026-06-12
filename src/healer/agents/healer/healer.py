"""The Healer agent and its orchestrator hook."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from healer.agents.detector import Detector
from healer.agents.detector.contracts import Signal, SignalType
from healer.agents.diagnostician import DiagnosisResult, Diagnostician
from healer.agents.healer.planner import plan_patch
from healer.llm.contracts import Diagnosis
from healer.models import Event, EventType, OutboxRecord, OutboxStatus, RunState
from healer.notifications import Notification, NotificationLevel, NullNotifier
from healer.notifications.notifier import Notifier
from healer.policy import GuardrailDecision, Guardrails
from healer.security import AuditLog
from healer.state_store import StateStore

# Signal types that represent an actual failure the healer can act on.
_FAILURE_SIGNALS = frozenset({SignalType.STEP_FAILURE, SignalType.RUN_STUCK})

# Predictive (degradation) signals — acted on pre-emptively, before a hard fail.
_PREDICTIVE_SIGNALS = frozenset(
    {SignalType.LATENCY_DEGRADED, SignalType.ERROR_RATE_RISING}
)


class HealDecision(BaseModel):
    """The healer's decision for one heal cycle (returned for inspection/audit)."""

    model_config = ConfigDict(frozen=True)

    approved: bool
    diagnosis: Diagnosis | None = None
    tier: str | None = None
    reason: str = ""
    patch: dict[str, Any] | None = None


class Healer:
    """Detect → diagnose → guardrail → apply, as an orchestrator heal hook."""

    def __init__(
        self,
        store: StateStore,
        diagnostician: Diagnostician,
        *,
        detector: Detector | None = None,
        guardrails: Guardrails | None = None,
        audit: AuditLog | None = None,
        notifier: Notifier | None = None,
    ) -> None:
        self._store = store
        self._diagnostician = diagnostician
        self._detector = detector or Detector()
        self._guardrails = guardrails or Guardrails()
        self._audit = audit
        self._notifier = notifier or NullNotifier()
        self._predicted: set[str] = set()  # dedupe predictive alerts per run+signal

    # ------------------------------------------------------------------ #
    # Orchestrator hook
    # ------------------------------------------------------------------ #
    def make_hook(self):
        """Return a :data:`~healer.orchestrator.HealHook` bound to this healer."""

        async def hook(state: RunState, _orch: Any) -> dict[str, Any] | None:
            decision = await self.heal(state)
            return decision.patch if decision.approved else None

        return hook

    def make_monitor(self):
        """Return a monitor callback the orchestrator calls between steps.

        Enables PREDICTIVE healing: a degrading run (rising latency or error
        rate) is flagged and alerted before it hard-fails.
        """

        async def monitor(run_id: str) -> None:
            state = await self._store.project_run_state(run_id)
            if state is not None:
                await self.assess(state)

        return monitor

    async def assess(self, state: RunState) -> list[Signal]:
        """Pre-emptively check a running pipeline for degradation signals.

        Returns the predictive signals detected. Each distinct signal raises one
        WARNING notification + audit entry (deduped per run), so operators are
        warned *before* a hard failure without alert spam.
        """

        events = await self._store.get_events(state.run_id)
        predictive = [
            s for s in self._detector.inspect(events) if s.type in _PREDICTIVE_SIGNALS
        ]
        for sig in predictive:
            key = f"{state.run_id}:{sig.type.value}"
            if key in self._predicted:
                continue
            self._predicted.add(key)
            if self._audit is not None:
                self._audit.record(
                    actor="healer-agent",
                    action="degradation_detected",
                    run_id=state.run_id,
                    details={
                        "signal": sig.type.value,
                        "step": sig.step_name,
                        "evidence": sig.evidence,
                    },
                )
            await self._notifier.notify(
                Notification(
                    level=NotificationLevel.WARNING,
                    title=f"Run {state.run_id} is degrading",
                    message=f"{sig.type.value}: {sig.message}",
                    run_id=state.run_id,
                    details={"signal": sig.type.value, **sig.evidence},
                )
            )
        return predictive

    async def heal(self, state: RunState) -> HealDecision:
        """Run one heal cycle for a failed run and return the decision."""

        events = await self._store.get_events(state.run_id)

        # AUTO-ROLLBACK: if the most recent applied fix was followed by another
        # failure of the same step, the fix did not work — revert it (restore the
        # pre-fix context) and escalate rather than pile another fix on top.
        if self._applied_fix_failed(events, state):
            return await self._rollback(state, events)

        signal = self._failure_signal(events)
        if signal is None:
            return HealDecision(approved=False, reason="no actionable failure signal")

        result: DiagnosisResult = await self._diagnostician.diagnose(signal)
        diagnosis = result.diagnosis

        attempts = self._prior_attempts_for_fix_type(events, diagnosis.fix_type.value)
        decision: GuardrailDecision = self._guardrails.evaluate(
            diagnosis, attempts_for_fix_type=attempts
        )

        # Audit: record the diagnosis + guardrail decision (idempotent per cycle).
        await self._record_diagnosis(state, result, decision)
        self._audit_record(state, result, decision)

        if not decision.approved:
            # Escalation: a human needs to look. Notify (redacted) and stop.
            await self._notifier.notify(
                Notification(
                    level=NotificationLevel.CRITICAL,
                    title=f"Heal escalated for run {state.run_id}",
                    message=decision.reason,
                    run_id=state.run_id,
                    details={
                        "failed_step": state.failed_step,
                        "fix_type": diagnosis.fix_type.value,
                        "confidence": diagnosis.confidence,
                    },
                )
            )
            return HealDecision(
                approved=False,
                diagnosis=diagnosis,
                tier=result.tier.value,
                reason=decision.reason,
            )

        patch = plan_patch(diagnosis, attempt=state.heal_attempts)
        await self._record_action(state, diagnosis.fix_type.value, patch)
        await self._notifier.notify(
            Notification(
                level=NotificationLevel.INFO,
                title=f"Auto-healed run {state.run_id}",
                message=f"applied {diagnosis.fix_type.value} to '{state.failed_step}'",
                run_id=state.run_id,
                details={"tier": result.tier.value, "confidence": diagnosis.confidence},
            )
        )
        return HealDecision(
            approved=True,
            diagnosis=diagnosis,
            tier=result.tier.value,
            reason=decision.reason,
            patch=patch,
        )

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #
    def _failure_signal(self, events: list[Event]) -> Signal | None:
        for sig in self._detector.inspect(events):
            if sig.type in _FAILURE_SIGNALS:
                return sig
        return None

    @staticmethod
    def _prior_attempts_for_fix_type(events: list[Event], fix_type: str) -> int:
        return sum(
            1
            for e in events
            if e.type == EventType.HEAL_DIAGNOSED
            and e.payload.get("fix_type") == fix_type
            and e.payload.get("approved") is True
        )

    @staticmethod
    def _applied_fix_failed(events: list[Event], state: RunState) -> bool:
        """True if the last applied fix was followed by another failure.

        Looks for a STEP_FAILED that occurred *after* the most recent HEAL_APPLIED
        — i.e. the run was healed, resumed, and failed again, so the fix did not
        actually work and must be rolled back.
        """

        last_applied_seq = max(
            (e.seq for e in events if e.type == EventType.HEAL_APPLIED),
            default=None,
        )
        if last_applied_seq is None:
            return False
        # Don't roll back the same cycle twice.
        last_rollback_seq = max(
            (e.seq for e in events if e.type == EventType.HEAL_ROLLBACK),
            default=-1,
        )
        if last_rollback_seq > last_applied_seq:
            return False
        return any(
            e.type == EventType.STEP_FAILED and e.seq > last_applied_seq for e in events
        )

    async def _rollback(self, state: RunState, events: list[Event]) -> HealDecision:
        """Revert the failed fix's context and escalate."""

        prev_fix = next(
            (
                e.payload.get("fix_type")
                for e in reversed(events)
                if e.type == EventType.HEAL_DIAGNOSED and e.payload.get("approved")
            ),
            "unknown",
        )
        # Restore context to the pre-fix snapshot: drop the healer's `_heal` key
        # so adapters stop honouring the failed instruction.
        reverted = {k: v for k, v in state.context.items() if k != "_heal"}
        reverted["_heal"] = {"rolled_back": True, "reverted_fix": prev_fix}

        await self._store.append_event(
            Event(
                run_id=state.run_id,
                type=EventType.HEAL_ROLLBACK,
                step_name=state.failed_step,
                idempotency_key=f"{state.run_id}:rollback:{state.heal_attempts}",
                payload={"context": reverted, "reverted_fix": prev_fix},
            )
        )
        if self._audit is not None:
            self._audit.record(
                actor="healer-agent",
                action="heal_rolled_back",
                run_id=state.run_id,
                details={"reverted_fix": prev_fix, "failed_step": state.failed_step},
            )
        await self._notifier.notify(
            Notification(
                level=NotificationLevel.CRITICAL,
                title=f"Auto-rollback on run {state.run_id}",
                message=(
                    f"fix '{prev_fix}' did not resolve '{state.failed_step}'; "
                    "reverted and escalated for human review"
                ),
                run_id=state.run_id,
                details={"failed_step": state.failed_step, "reverted_fix": prev_fix},
            )
        )
        return HealDecision(
            approved=False,
            reason=f"previous fix '{prev_fix}' did not resolve the failure; rolled back",
        )

    def _audit_record(
        self, state: RunState, result: DiagnosisResult, decision: GuardrailDecision
    ) -> None:
        """Write a tamper-evident, secret-redacted audit entry (if configured)."""

        if self._audit is None:
            return
        self._audit.record(
            actor="healer-agent",
            action="heal_approved" if decision.approved else "heal_escalated",
            run_id=state.run_id,
            details={
                "failed_step": state.failed_step,
                "fix_type": result.diagnosis.fix_type.value,
                "confidence": result.diagnosis.confidence,
                "tier": result.tier.value,
                "reason": decision.reason,
            },
        )

    async def _record_diagnosis(
        self, state: RunState, result: DiagnosisResult, decision: GuardrailDecision
    ) -> None:
        ev = Event(
            run_id=state.run_id,
            type=EventType.HEAL_DIAGNOSED,
            step_name=state.failed_step,
            idempotency_key=f"{state.run_id}:diagnosed:{state.heal_attempts}",
            payload={
                "fix_type": result.diagnosis.fix_type.value,
                "confidence": result.diagnosis.confidence,
                "tier": result.tier.value,
                "root_cause": result.diagnosis.root_cause,
                "approved": decision.approved,
                "requires_approval": decision.requires_approval,
                "reason": decision.reason,
            },
        )
        await self._store.append_event(ev)

    async def _record_action(
        self, state: RunState, fix_type: str, patch: dict[str, Any]
    ) -> None:
        """Record the intended fix in the outbox (transactional, exactly-once)."""

        record = OutboxRecord(
            run_id=state.run_id,
            action_type=fix_type,
            payload=patch,
            idempotency_key=f"{state.run_id}:heal:{state.heal_attempts}:apply",
        )
        await self._store.enqueue_outbox(record)
        # The "apply" is resuming the run from its checkpoint; mark it sent so the
        # outbox reflects that the side effect was carried out.
        await self._store.mark_outbox(record.id, OutboxStatus.SENT)
