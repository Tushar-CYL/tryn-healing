"""Policy and guardrails — the safety gate between a diagnosis and an action.

This is the layer that makes autonomous healing *safe enough to enable*. No fix
is ever applied unless it passes the guardrails, which enforce:

* **Allow-list** — only fix types the operator has permitted may be auto-applied.
* **Confidence gating** — a fix is auto-applied only when the diagnosis
  confidence meets a threshold; below it the fix is *escalated* for human
  approval instead of applied blindly.
* **No-repeat / anti-loop** — the same fix type is not re-applied to a run that
  already tried (and failed) it, which (together with the orchestrator's circuit
  breaker) prevents healing loops and acts as a pragmatic auto-rollback: a fix
  that didn't work is abandoned rather than retried forever.
* **Policy-as-code** — all of the above is data (:class:`HealPolicy`), loadable
  per-deployment from YAML/JSON, so operators tune autonomy without code changes.
"""

from healer.policy.guardrails import GuardrailDecision, Guardrails, HealPolicy

__all__ = ["HealPolicy", "Guardrails", "GuardrailDecision"]
