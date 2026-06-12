"""Detector layer — turns raw events into actionable signals.

The detector is the first agent in the healing loop. It does not call an LLM; it
is fast, deterministic classification that answers three questions:

1. **What kind of failure is this?** (:class:`FailureKind`) — derived from the
   error text/payload by cheap heuristics. This classification feeds the
   diagnostician's rule-based *fast path* (P5), letting obvious failures skip the
   LLM entirely.
2. **Is a run stuck or timed out?** — a run sitting in ``RUNNING`` with no
   progress past a deadline is a failure even if no error was reported.
3. **Is a run trending toward failure?** (predictive) — rising step latency or a
   climbing error rate flags a *degraded* run before it hard-fails.

The detector emits :class:`Signal` objects; it never mutates run state itself.
"""

from healer.agents.detector.classifier import classify_failure
from healer.agents.detector.contracts import FailureKind, Severity, Signal, SignalType
from healer.agents.detector.detector import Detector

__all__ = [
    "Detector",
    "Signal",
    "SignalType",
    "FailureKind",
    "Severity",
    "classify_failure",
]
