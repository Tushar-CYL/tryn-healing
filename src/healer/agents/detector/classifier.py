"""Heuristic failure classifier.

Maps an error string (and optional structured hints) to a :class:`FailureKind`
using ordered regex rules. This is deliberately cheap and deterministic — it is
the input to the diagnostician's rule-based fast path, so it must never call an
LLM or do I/O.

Inputs are treated as *untrusted*: the text may come from an external app's logs.
We only pattern-match; we never evaluate or execute it.
"""

from __future__ import annotations

import re
from typing import Any

from healer.agents.detector.contracts import FailureKind

# Ordered (kind, pattern) rules. First match wins, so more specific patterns
# come before broader ones. Patterns are case-insensitive.
_RULES: list[tuple[FailureKind, re.Pattern[str]]] = [
    # --- ML / neural-network specific (first, so they beat generic kinds) ---
    (
        FailureKind.CONTEXT_LENGTH,
        re.compile(
            r"(context (length|window)|maximum context|too many tokens"
            r"|sequence length|max_tokens|reduce the length|exceeds? .*token)",
            re.I,
        ),
    ),
    (
        FailureKind.OUT_OF_MEMORY,
        re.compile(
            r"(cuda out of memory|gpu .*memory|torch\.cuda\.outofmemoryerror"
            r"|oom-?kill|cublas_status_alloc|hbm|device .*out of memory)",
            re.I,
        ),
    ),
    (
        FailureKind.MODEL_ERROR,
        re.compile(
            r"(\bnan\b|inf(inity)? (loss|gradient)|loss is nan|exploding gradient"
            r"|shape mismatch|size mismatch|dimension (mismatch|out of range)"
            r"|expected .*dtype|cuda error|cudnn|device-side assert|nccl)",
            re.I,
        ),
    ),
    (
        FailureKind.MODEL_NOT_FOUND,
        re.compile(
            r"(model (not found|does not exist)|checkpoint .*(not found|missing)"
            r"|no such model|weights .*(not found|missing)|failed to load model"
            r"|repository not found|pull model)",
            re.I,
        ),
    ),
    (
        FailureKind.DEPENDENCY,
        re.compile(
            r"(modulenotfounderror|no module named|importerror|cannot import"
            r"|package .*not (found|installed)|version conflict|incompatible version)",
            re.I,
        ),
    ),
    (
        FailureKind.DATA_ERROR,
        re.compile(
            r"(corrupt(ed)? (file|data|dataset)|empty (dataset|file|batch)"
            r"|unable to (read|parse)|malformed|decode error|unicodedecodeerror"
            r"|file is empty|no data)",
            re.I,
        ),
    ),
    (
        FailureKind.RATE_LIMIT,
        re.compile(r"\b(429|rate[\s_-]?limit|too many requests|throttl|quota exceeded)\b", re.I),
    ),
    (
        FailureKind.AUTH,
        re.compile(
            r"\b(401|403|unauthor|forbidden|invalid (api )?key|expired token"
            r"|authentication failed|permission denied)\b",
            re.I,
        ),
    ),
    (
        FailureKind.TIMEOUT,
        re.compile(
            r"\b(timed? ?out|timeout|deadline exceeded|etimedout|read timed out)\b", re.I
        ),
    ),
    (
        FailureKind.NETWORK,
        re.compile(
            r"\b(connection (refused|reset|aborted)|econnrefused|econnreset|dns"
            r"|name resolution|network is unreachable|ssl)\b",
            re.I,
        ),
    ),
    (
        FailureKind.NOT_FOUND,
        re.compile(r"\b(404|not found|no such (file|host|resource))\b", re.I),
    ),
    (
        FailureKind.BAD_PARAMETER,
        re.compile(
            r"\b(400|422|bad request|validation (error|failed)"
            r"|invalid (param|argument|value|input)"
            r"|missing (required )?(field|param)|schema)\b",
            re.I,
        ),
    ),
    (
        FailureKind.RESOURCE,
        re.compile(
            r"\b(out of memory|oom|disk full|no space left|resource exhausted"
            r"|memory limit)\b",
            re.I,
        ),
    ),
    (
        FailureKind.SERVER_ERROR,
        re.compile(
            r"\b(5\d{2}|internal server error|service unavailable|bad gateway"
            r"|gateway timeout)\b",
            re.I,
        ),
    ),
]


def classify_failure(
    error: str | None,
    *,
    hint_kind: str | None = None,
    payload: dict[str, Any] | None = None,
) -> FailureKind:
    """Classify a failure into a :class:`FailureKind`.

    Resolution order:
    1. An explicit ``hint_kind`` (e.g. the ``kind`` a :class:`StepFailed` carried)
       if it names a known kind — the producer knows best.
    2. A numeric ``status_code`` in ``payload`` (fast, unambiguous).
    3. Regex rules over the error text.
    Falls back to :attr:`FailureKind.UNKNOWN`.
    """

    # 1. Trust an explicit, valid hint from the producer.
    if hint_kind:
        try:
            return FailureKind(hint_kind)
        except ValueError:
            pass

    # 2. Structured HTTP status code, if present.
    payload = payload or {}
    code = payload.get("status_code")
    if isinstance(code, int):
        kind = _kind_for_status(code)
        if kind is not None:
            return kind

    # 3. Pattern-match the (untrusted) error text.
    text = (error or "").strip()
    if not text:
        return FailureKind.UNKNOWN
    for kind, pattern in _RULES:
        if pattern.search(text):
            return kind
    return FailureKind.UNKNOWN


def _kind_for_status(code: int) -> FailureKind | None:
    if code == 429:
        return FailureKind.RATE_LIMIT
    if code in (401, 403):
        return FailureKind.AUTH
    if code == 404:
        return FailureKind.NOT_FOUND
    if code in (400, 422):
        return FailureKind.BAD_PARAMETER
    if code == 408 or code == 504:
        return FailureKind.TIMEOUT
    if 500 <= code <= 599:
        return FailureKind.SERVER_ERROR
    return None
