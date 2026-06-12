"""Rule-based fast path — map a known failure kind to a diagnosis without an LLM.

These rules cover the common, unambiguous failures so the diagnostician resolves
them instantly and for free. Anything not covered here (``UNKNOWN`` or a
genuinely ambiguous case) returns ``None`` and falls through to the cache/LLM
tiers.

The mapping is deliberately conservative: high confidence only where the
remediation is obvious and safe; otherwise it declines and lets a model reason.
"""

from __future__ import annotations

from typing import Any

from healer.agents.detector.contracts import FailureKind, Signal
from healer.llm.contracts import Diagnosis, FixType


def rule_based_diagnosis(signal: Signal) -> Diagnosis | None:
    """Return a confident :class:`Diagnosis` for well-known failures, else ``None``."""

    kind = signal.failure_kind
    builder = _RULES.get(kind)
    if builder is None:
        return None
    return builder(signal)


def _rate_limit(signal: Signal) -> Diagnosis:
    return Diagnosis(
        root_cause="Upstream rate-limited the request (HTTP 429 / throttling).",
        fix_type=FixType.RETRY_WITH_BACKOFF,
        confidence=0.9,
        reasoning="Rate-limit errors are transient; back off and retry is the standard remedy.",
        parameters={"backoff_seconds": 5, "max_retries": 3},
        is_transient=True,
    )


def _timeout(signal: Signal) -> Diagnosis:
    return Diagnosis(
        root_cause="The step exceeded its time budget (timeout / slow upstream).",
        fix_type=FixType.RETRY_WITH_BACKOFF,
        confidence=0.75,
        reasoning="Timeouts are often transient; a backed-off retry frequently succeeds.",
        parameters={"backoff_seconds": 3, "max_retries": 2},
        is_transient=True,
    )


def _network(signal: Signal) -> Diagnosis:
    return Diagnosis(
        root_cause="A transient network error broke the connection.",
        fix_type=FixType.RETRY_WITH_BACKOFF,
        confidence=0.8,
        reasoning="Connection resets/refusals are usually transient; retry with backoff.",
        parameters={"backoff_seconds": 2, "max_retries": 3},
        is_transient=True,
    )


def _server_error(signal: Signal) -> Diagnosis:
    return Diagnosis(
        root_cause="The upstream service returned a 5xx server error.",
        fix_type=FixType.RETRY_WITH_BACKOFF,
        confidence=0.7,
        reasoning="5xx errors are often transient upstream faults; a brief backoff retry is safe.",
        parameters={"backoff_seconds": 4, "max_retries": 2},
        is_transient=True,
    )


def _auth(signal: Signal) -> Diagnosis:
    return Diagnosis(
        root_cause="Authentication/authorization failed (expired or invalid credential).",
        fix_type=FixType.REFRESH_CREDENTIAL,
        confidence=0.8,
        reasoning="401/403 indicates a credential problem; refreshing the token is the safe step.",
        parameters={},
        is_transient=False,
    )


def _bad_parameter(signal: Signal) -> Diagnosis:
    # A bad parameter usually needs context to fix, so confidence is modest and
    # we hand specifics to the healer/LLM rather than guessing a value.
    return Diagnosis(
        root_cause="An input parameter was invalid or missing.",
        fix_type=FixType.FIX_PARAMETER,
        confidence=0.55,
        reasoning="Validation/400 errors point to a bad input; the parameter must be corrected.",
        parameters={},
        is_transient=False,
    )


def _resource(signal: Signal) -> Diagnosis:
    return Diagnosis(
        root_cause="A resource limit was hit (memory/disk/quota exhausted).",
        fix_type=FixType.ESCALATE,
        confidence=0.6,
        reasoning="Resource exhaustion rarely self-heals by retry; escalate for capacity action.",
        parameters={},
        is_transient=False,
    )


def _out_of_memory(signal: Signal) -> Diagnosis:
    # GPU/CUDA OOM: the standard remedy is to shrink the batch size and retry.
    return Diagnosis(
        root_cause="Ran out of (GPU) memory during the step.",
        fix_type=FixType.FIX_PARAMETER,
        confidence=0.75,
        reasoning="OOM is commonly fixed by reducing batch size / enabling grad accumulation.",
        parameters={"batch_size_scale": 0.5, "retry": True},
        is_transient=False,
    )


def _context_length(signal: Signal) -> Diagnosis:
    return Diagnosis(
        root_cause="Input exceeded the model's context window.",
        fix_type=FixType.FIX_PARAMETER,
        confidence=0.8,
        reasoning="Truncate/summarize the prompt or lower max_tokens to fit the window.",
        parameters={"truncate_input": True, "reduce_max_tokens": True},
        is_transient=False,
    )


def _model_error(signal: Signal) -> Diagnosis:
    # NaN loss / shape / CUDA errors usually need code or hyperparameter changes.
    return Diagnosis(
        root_cause="Model/compute error (NaN loss, shape/dtype mismatch, or CUDA fault).",
        fix_type=FixType.ESCALATE,
        confidence=0.55,
        reasoning="These usually need a code/hyperparameter change; escalate with context.",
        parameters={},
        is_transient=False,
    )


def _model_not_found(signal: Signal) -> Diagnosis:
    return Diagnosis(
        root_cause="The requested model/checkpoint/weights could not be found.",
        fix_type=FixType.REROUTE,
        confidence=0.6,
        reasoning="Pull the model or route to an available fallback model/endpoint.",
        parameters={"use_fallback_model": True},
        is_transient=False,
    )


def _dependency(signal: Signal) -> Diagnosis:
    return Diagnosis(
        root_cause="A missing or incompatible dependency/module.",
        fix_type=FixType.ESCALATE,
        confidence=0.6,
        reasoning="Dependency/version problems need an install or pin; escalate to an operator.",
        parameters={},
        is_transient=False,
    )


def _data_error(signal: Signal) -> Diagnosis:
    return Diagnosis(
        root_cause="The input data was corrupt, empty, or unreadable.",
        fix_type=FixType.SKIP_STEP,
        confidence=0.5,
        reasoning="Skip/quarantine the bad record where safe, else escalate for a data fix.",
        parameters={"quarantine_bad_record": True},
        is_transient=False,
    )


# Map of confidently-handled kinds. NOT_FOUND and UNKNOWN intentionally absent so
# they fall through to the cache/LLM tiers (they need context to diagnose).
_RULES: dict[FailureKind, Any] = {
    FailureKind.RATE_LIMIT: _rate_limit,
    FailureKind.TIMEOUT: _timeout,
    FailureKind.NETWORK: _network,
    FailureKind.SERVER_ERROR: _server_error,
    FailureKind.AUTH: _auth,
    FailureKind.BAD_PARAMETER: _bad_parameter,
    FailureKind.RESOURCE: _resource,
    FailureKind.OUT_OF_MEMORY: _out_of_memory,
    FailureKind.CONTEXT_LENGTH: _context_length,
    FailureKind.MODEL_ERROR: _model_error,
    FailureKind.MODEL_NOT_FOUND: _model_not_found,
    FailureKind.DEPENDENCY: _dependency,
    FailureKind.DATA_ERROR: _data_error,
}
