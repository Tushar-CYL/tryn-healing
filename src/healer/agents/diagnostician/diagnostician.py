"""The tiered Diagnostician agent.

Resolves a failure :class:`Signal` into a structured
:class:`~healer.llm.contracts.Diagnosis`, trying the cheapest tier first:

``rule fast-path -> KB cache -> cheap LLM -> strong LLM``

The result records which tier answered (:class:`DiagnosisTier`) so cost/latency
can be measured (the analytics in P8). The diagnostician never mutates run state
and never applies a fix — it only *decides*; the healer (P6) acts.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from healer.agents.detector.contracts import Signal
from healer.agents.diagnostician.prompts import build_diagnosis_messages
from healer.agents.diagnostician.rules import rule_based_diagnosis
from healer.llm.base import LLMError, LLMProvider
from healer.llm.contracts import Diagnosis, FixType


class DiagnosisTier(StrEnum):
    """Which tier produced the diagnosis (for cost/latency analytics)."""

    RULE = "rule"
    CACHE = "cache"
    LLM_CHEAP = "llm_cheap"
    LLM_STRONG = "llm_strong"
    FALLBACK = "fallback"


class DiagnosisResult(BaseModel):
    """A diagnosis plus the tier and provider that produced it."""

    model_config = ConfigDict(frozen=True)

    diagnosis: Diagnosis
    tier: DiagnosisTier
    provider: str | None = None
    cached: bool = False


class CachedDiagnosis(BaseModel):
    """A stored diagnosis returned by the cache, with a similarity score."""

    diagnosis: Diagnosis
    score: float = Field(ge=0.0, le=1.0)
    summary: str = ""


class DiagnosisCache(Protocol):
    """Pluggable similar-incident cache (implemented by the P7 knowledge base)."""

    async def lookup(self, signal: Signal) -> CachedDiagnosis | None:
        """Return the most similar past diagnosis, or ``None``."""

    async def store(self, signal: Signal, diagnosis: Diagnosis) -> None:
        """Persist a diagnosis for future reuse."""


class Diagnostician:
    """Tiered failure diagnostician."""

    def __init__(
        self,
        *,
        provider: LLMProvider | None = None,
        strong_provider: LLMProvider | None = None,
        cache: DiagnosisCache | None = None,
        cache_min_score: float = 0.85,
        cheap_min_confidence: float = 0.6,
    ) -> None:
        self._provider = provider
        self._strong = strong_provider
        self._cache = cache
        self._cache_min_score = cache_min_score
        self._cheap_min_confidence = cheap_min_confidence

    async def diagnose(self, signal: Signal) -> DiagnosisResult:
        """Diagnose a failure signal using the cheapest tier that can answer."""

        # Tier 1 — rule-based fast path (free, instant).
        rule = rule_based_diagnosis(signal)
        if rule is not None:
            await self._maybe_cache(signal, rule)
            return DiagnosisResult(diagnosis=rule, tier=DiagnosisTier.RULE)

        # Tier 2 — knowledge-base cache (free, instant).
        if self._cache is not None:
            hit = await self._cache.lookup(signal)
            if hit is not None and hit.score >= self._cache_min_score:
                return DiagnosisResult(
                    diagnosis=hit.diagnosis, tier=DiagnosisTier.CACHE, cached=True
                )

        # Tier 3 — cheap/local model.
        if self._provider is not None:
            result = await self._llm_diagnose(signal, self._provider, DiagnosisTier.LLM_CHEAP)
            if result is not None:
                if (
                    result.diagnosis.confidence >= self._cheap_min_confidence
                    or self._strong is None
                ):
                    await self._maybe_cache(signal, result.diagnosis)
                    return result

        # Tier 4 — strong model (escalation on low confidence / cheap unavailable).
        if self._strong is not None:
            result = await self._llm_diagnose(signal, self._strong, DiagnosisTier.LLM_STRONG)
            if result is not None:
                await self._maybe_cache(signal, result.diagnosis)
                return result

        # No tier could diagnose — return a safe, explicit escalation.
        return DiagnosisResult(diagnosis=_escalation_fallback(signal), tier=DiagnosisTier.FALLBACK)

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #
    async def _llm_diagnose(
        self, signal: Signal, provider: LLMProvider, tier: DiagnosisTier
    ) -> DiagnosisResult | None:
        messages = build_diagnosis_messages(signal)
        try:
            diagnosis = await provider.structured(messages, Diagnosis)
        except LLMError:
            return None
        return DiagnosisResult(diagnosis=diagnosis, tier=tier, provider=provider.name)

    async def _maybe_cache(self, signal: Signal, diagnosis: Diagnosis) -> None:
        if self._cache is not None:
            await self._cache.store(signal, diagnosis)


def _escalation_fallback(signal: Signal) -> Diagnosis:
    """A conservative diagnosis used when no tier could decide."""

    return Diagnosis(
        root_cause=f"Could not automatically diagnose failure ({signal.failure_kind.value}).",
        fix_type=FixType.ESCALATE,
        confidence=0.0,
        reasoning="No rule, cached incident, or model produced a diagnosis; escalating to a human.",
        parameters={},
        is_transient=False,
    )
