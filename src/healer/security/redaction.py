"""Secret redaction.

Failure logs, payloads and contexts frequently contain credentials (API keys,
bearer tokens, passwords, connection strings). Before anything is persisted to
the audit log, sent to an LLM, or surfaced in the UI, it is passed through here
so secrets are masked. This is defense-in-depth: even if an upstream app logs a
token, the healer never stores or forwards it in the clear.
"""

from __future__ import annotations

import re
from typing import Any

_MASK = "***REDACTED***"

# Keys whose *values* are always masked, regardless of content.
_SENSITIVE_KEY = re.compile(
    r"(api[_-]?key|secret|token|password|passwd|authorization|auth|credential"
    r"|access[_-]?key|private[_-]?key|client[_-]?secret|session)",
    re.I,
)

# Value patterns that look like secrets even under an innocuous key.
_VALUE_PATTERNS = [
    re.compile(r"\bBearer\s+[A-Za-z0-9._\-]+", re.I),
    re.compile(r"\b(sk|pk|rk)-[A-Za-z0-9]{16,}\b"),  # OpenAI-style keys
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),             # AWS access key id
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),   # GitHub tokens
    re.compile(r"\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+"),  # JWT
]


def redact_text(text: str | None) -> str:
    """Mask secret-looking substrings in a string."""

    if not text:
        return ""
    out = text
    for pattern in _VALUE_PATTERNS:
        out = pattern.sub(_MASK, out)
    return out


def redact(value: Any) -> Any:
    """Recursively redact a JSON-like structure.

    Values under sensitive keys are fully masked; all strings are scanned for
    secret-looking patterns. Structure is preserved so the data stays useful.
    """

    if isinstance(value, dict):
        result: dict[Any, Any] = {}
        for key, val in value.items():
            if isinstance(key, str) and _SENSITIVE_KEY.search(key):
                result[key] = _MASK
            else:
                result[key] = redact(val)
        return result
    if isinstance(value, list):
        return [redact(v) for v in value]
    if isinstance(value, str):
        return redact_text(value)
    return value
