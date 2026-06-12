"""Diagnostician layer — turns a failure :class:`Signal` into a :class:`Diagnosis`.

The diagnostician is **tiered for cost and speed** — it tries the cheapest source
that can answer, and only escalates when needed:

1. **Rule-based fast path** — a known :class:`FailureKind` maps directly to a
   remediation strategy (e.g. ``RATE_LIMIT -> retry_with_backoff``). Free and
   instant; no LLM call.
2. **Knowledge-base cache** — a similar past incident's diagnosis is reused.
   Free and instant. (Wired in P7; a pluggable :class:`DiagnosisCache` protocol
   is defined here so P5 stands alone.)
3. **Cheap model** — the configured (typically local/cheap) LLM produces a
   structured :class:`Diagnosis`.
4. **Strong model** — if the cheap model is unavailable or low-confidence, an
   optional stronger model is consulted.

Every diagnosis is the validated :class:`~healer.llm.contracts.Diagnosis` schema,
so the healer (P6) always receives a typed, bounded decision.
"""

from healer.agents.diagnostician.diagnostician import (
    DiagnosisCache,
    DiagnosisResult,
    DiagnosisTier,
    Diagnostician,
)
from healer.agents.diagnostician.rules import rule_based_diagnosis

__all__ = [
    "Diagnostician",
    "DiagnosisResult",
    "DiagnosisTier",
    "DiagnosisCache",
    "rule_based_diagnosis",
]
