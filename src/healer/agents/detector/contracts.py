"""Typed contracts for the detector."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from healer.models import utcnow


class FailureKind(StrEnum):
    """A coarse classification of *why* a step failed.

    Deliberately small and provider-agnostic. The diagnostician maps these to a
    remediation strategy on its rule-based fast path, so most known failures are
    resolved without an LLM call.
    """

    RATE_LIMIT = "rate_limit"        # 429 / throttled / quota
    TIMEOUT = "timeout"              # deadline exceeded / slow upstream
    NETWORK = "network"              # connection refused/reset/DNS
    AUTH = "auth"                    # 401/403 / expired token / invalid key
    BAD_PARAMETER = "bad_parameter"  # 400 / validation / missing field
    NOT_FOUND = "not_found"          # 404 / missing resource
    SERVER_ERROR = "server_error"    # 5xx upstream fault
    RESOURCE = "resource"            # OOM / disk full / quota exhausted
    # --- ML / neural-network specific ---
    OUT_OF_MEMORY = "out_of_memory"      # GPU/CUDA OOM, allocation failure
    MODEL_ERROR = "model_error"          # NaN/Inf loss, shape/dtype mismatch, CUDA error
    CONTEXT_LENGTH = "context_length"    # prompt/sequence exceeds model context window
    MODEL_NOT_FOUND = "model_not_found"  # model/checkpoint/weights missing
    DEPENDENCY = "dependency"            # import/module/package/version error
    DATA_ERROR = "data_error"            # corrupt/missing/empty dataset or file
    UNKNOWN = "unknown"              # could not classify


class Severity(StrEnum):
    """How urgent a signal is."""

    INFO = "info"
    WARNING = "warning"   # degraded / trending toward failure (predictive)
    ERROR = "error"       # a hard failure occurred
    CRITICAL = "critical"  # run cannot proceed / repeated failure


class SignalType(StrEnum):
    """What the detector observed."""

    STEP_FAILURE = "step_failure"        # a step reported a failure
    RUN_STUCK = "run_stuck"              # no progress past a deadline
    LATENCY_DEGRADED = "latency_degraded"  # step latency trending up (predictive)
    ERROR_RATE_RISING = "error_rate_rising"  # failures accumulating (predictive)


class Signal(BaseModel):
    """A detector observation that may warrant healing.

    Carries the ``trace_id`` so a downstream diagnosis/heal stays correlated with
    the originating run's trace.
    """

    model_config = ConfigDict(frozen=True)

    run_id: str
    type: SignalType
    severity: Severity
    failure_kind: FailureKind = FailureKind.UNKNOWN
    step_name: str | None = None
    message: str = ""
    evidence: dict[str, Any] = Field(default_factory=dict)
    trace_id: str | None = None
    detected_at: Any = Field(default_factory=utcnow)

    @property
    def is_actionable(self) -> bool:
        """True if this signal should trigger the healing loop."""

        return self.severity in (Severity.ERROR, Severity.CRITICAL) or self.type in (
            SignalType.LATENCY_DEGRADED,
            SignalType.ERROR_RATE_RISING,
        )
