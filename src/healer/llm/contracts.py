"""Typed contracts for the LLM layer.

These are the validated structures that cross the boundary between the agents
and a model. The :class:`Diagnosis` is the most important: rather than parsing
free text, the diagnostician (P5) asks the model to return *this* shape, so the
healer (P6) receives a typed, bounded decision it can act on safely. This is the
same fail-closed discipline the core uses everywhere.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class Role(StrEnum):
    """Chat message role."""

    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"


class ChatMessage(BaseModel):
    """A single message in a chat completion request."""

    model_config = ConfigDict(frozen=True)

    role: Role
    content: str


class LLMResult(BaseModel):
    """The outcome of a plain (unstructured) completion call."""

    text: str
    model: str
    provider: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cost_usd: float | None = None
    raw: dict[str, Any] = Field(default_factory=dict, repr=False)


class FixType(StrEnum):
    """The bounded set of remediation strategies the healer can apply.

    Constraining the model to this enum (via Instructor) keeps healing actions
    inside what the guardrails know how to authorize — the model cannot invent
    an arbitrary, unvetted action.
    """

    RETRY = "retry"                  # transient error: just try again
    RETRY_WITH_BACKOFF = "retry_with_backoff"  # rate-limit / overload
    FIX_PARAMETER = "fix_parameter"  # a bad/missing input parameter
    REROUTE = "reroute"              # switch provider/endpoint/region
    REFRESH_CREDENTIAL = "refresh_credential"  # expired token/key
    SKIP_STEP = "skip_step"          # optional step; continue without it
    ESCALATE = "escalate"            # no safe automatic fix; ask a human
    NONE = "none"                    # not recoverable


class Diagnosis(BaseModel):
    """A structured root-cause diagnosis returned by the model.

    Produced via Instructor so the model output is validated against this schema
    before the healer ever sees it.
    """

    root_cause: str = Field(description="One-sentence root cause of the failure.")
    fix_type: FixType = Field(description="The single best remediation strategy.")
    confidence: float = Field(ge=0.0, le=1.0, description="0..1 confidence in this diagnosis.")
    reasoning: str = Field(description="Brief justification, grounded in the provided evidence.")
    parameters: dict[str, Any] = Field(
        default_factory=dict,
        description="Fix parameters, e.g. {'backoff_seconds': 5} or {'param':'date','value':...}.",
    )
    is_transient: bool = Field(
        default=False, description="True if the failure looks transient (safe to retry)."
    )
