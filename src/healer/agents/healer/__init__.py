"""Healer agent — turns a diagnosis into a guarded, applied fix.

The healer closes the loop. Given a failed run it:

1. Builds a failure :class:`Signal` from the run's events (via the detector).
2. Asks the :class:`Diagnostician` for a structured, tiered :class:`Diagnosis`.
3. Runs the :class:`Guardrails` to decide whether the fix may be auto-applied.
4. If approved, plans a **context patch** (the fix) and records an audit trail;
   if not, escalates (the run terminates pending a human).

It exposes :meth:`Healer.make_hook`, a :data:`~healer.orchestrator.HealHook`
the orchestrator calls during ``HEAL_PENDING``. Returning a patch resumes the
run from its last checkpoint; returning ``None`` escalates.
"""

from healer.agents.healer.healer import HealDecision, Healer
from healer.agents.healer.planner import plan_patch

__all__ = ["Healer", "HealDecision", "plan_patch"]
