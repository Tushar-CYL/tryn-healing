"""Knowledge-base tests (P7): storage, similarity lookup, and the learning loop
through the diagnostician's cache tier."""

from __future__ import annotations

from collections.abc import Sequence

from healer.agents.detector.contracts import FailureKind, Severity, Signal, SignalType
from healer.agents.diagnostician import DiagnosisTier, Diagnostician
from healer.knowledge import InMemoryKnowledgeBase, signal_to_text
from healer.llm.contracts import ChatMessage, Diagnosis, FixType
from healer.llm.mock_provider import MockProvider


def _signal(kind: FailureKind, *, message: str = "boom", step: str = "q") -> Signal:
    return Signal(
        run_id="r",
        type=SignalType.STEP_FAILURE,
        severity=Severity.ERROR,
        failure_kind=kind,
        step_name=step,
        message=message,
    )


def _diag(fix: FixType = FixType.FIX_PARAMETER, confidence: float = 0.8) -> Diagnosis:
    return Diagnosis(root_cause="rc", fix_type=fix, confidence=confidence, reasoning="why")


def _factory(diagnosis: Diagnosis):
    def factory(_m: type, _msgs: Sequence[ChatMessage]) -> Diagnosis:
        return diagnosis

    return factory


# --------------------------------------------------------------------------- #
# Knowledge base unit behaviour
# --------------------------------------------------------------------------- #
async def test_empty_kb_returns_none() -> None:
    kb = InMemoryKnowledgeBase()
    assert await kb.lookup(_signal(FailureKind.UNKNOWN)) is None


async def test_store_then_lookup_same_incident() -> None:
    kb = InMemoryKnowledgeBase()
    sig = _signal(FailureKind.BAD_PARAMETER, message="missing required field date")
    await kb.store(sig, _diag(FixType.FIX_PARAMETER))

    hit = await kb.lookup(_signal(FailureKind.BAD_PARAMETER, message="missing required field date"))
    assert hit is not None
    assert hit.score > 0.9
    assert hit.diagnosis.fix_type is FixType.FIX_PARAMETER


async def test_lookup_respects_same_kind_guard() -> None:
    kb = InMemoryKnowledgeBase(require_same_kind=True)
    await kb.store(_signal(FailureKind.BAD_PARAMETER, message="x"), _diag())
    # A different kind with identical text must not match.
    assert await kb.lookup(_signal(FailureKind.NOT_FOUND, message="x")) is None


async def test_similar_text_scores_high() -> None:
    kb = InMemoryKnowledgeBase()
    await kb.store(
        _signal(FailureKind.BAD_PARAMETER, message="missing required field date"),
        _diag(),
    )
    hit = await kb.lookup(
        _signal(FailureKind.BAD_PARAMETER, message="missing required field date please")
    )
    assert hit is not None
    assert hit.score >= 0.5


def test_signal_to_text_weights_kind() -> None:
    text = signal_to_text(_signal(FailureKind.RATE_LIMIT, message="boom"))
    assert text.count("rate_limit") >= 3


# --------------------------------------------------------------------------- #
# Learning loop through the diagnostician
# --------------------------------------------------------------------------- #
async def test_diagnostician_caches_llm_result_then_reuses_it() -> None:
    kb = InMemoryKnowledgeBase()
    # Provider returns a fix-parameter diagnosis for an UNKNOWN failure (rules
    # decline UNKNOWN, so it goes to the LLM the first time).
    provider = MockProvider(structured_factory=_factory(_diag(FixType.FIX_PARAMETER, 0.8)))
    diag = Diagnostician(provider=provider, cache=kb, cache_min_score=0.6)

    sig = _signal(FailureKind.UNKNOWN, message="weird opaque failure xyz")

    first = await diag.diagnose(sig)
    assert first.tier is DiagnosisTier.LLM_CHEAP
    assert len(provider.calls) == 1
    assert len(kb) == 1  # the LLM result was learned

    # Same failure again -> served from the cache, no second LLM call.
    second = await diag.diagnose(sig)
    assert second.tier is DiagnosisTier.CACHE
    assert second.cached is True
    assert len(provider.calls) == 1  # unchanged: LLM was NOT called again
    assert second.diagnosis.fix_type is FixType.FIX_PARAMETER


async def test_rule_diagnosis_is_also_learned() -> None:
    kb = InMemoryKnowledgeBase()
    diag = Diagnostician(cache=kb)
    # Rate-limit resolves via the rule tier, and is still stored for the record.
    await diag.diagnose(_signal(FailureKind.RATE_LIMIT, message="429"))
    assert len(kb) == 1
