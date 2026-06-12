"""Shared knowledge-base helpers."""

from __future__ import annotations

import re

from healer.agents.detector.contracts import Signal

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def signal_to_text(signal: Signal) -> str:
    """Produce a stable text representation of a failure for similarity matching.

    Combines the failure kind, step name and the (already-sanitized upstream)
    error message. The failure kind is weighted by repetition so that two
    incidents of the same kind score as strongly similar even when their free
    text differs.
    """

    kind = signal.failure_kind.value
    parts = [
        f"{kind} {kind} {kind}",  # weight the kind heavily
        signal.step_name or "",
        signal.message or "",
    ]
    return " ".join(p for p in parts if p).strip()


def tokenize(text: str) -> set[str]:
    """Lowercase token set used for token-overlap similarity."""

    return set(_TOKEN_RE.findall(text.lower()))


def jaccard(a: set[str], b: set[str]) -> float:
    """Jaccard similarity of two token sets, in ``[0, 1]``."""

    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0
