"""In-memory knowledge base (zero-dependency default).

Implements the :class:`~healer.agents.diagnostician.DiagnosisCache` protocol with
deterministic token-overlap (Jaccard) similarity. No external services, no model
downloads — ideal for tests, demos and small deployments. For large-scale
semantic matching use :class:`~healer.knowledge.chroma_kb.ChromaKnowledgeBase`.
"""

from __future__ import annotations

from dataclasses import dataclass

from healer.agents.detector.contracts import Signal
from healer.agents.diagnostician.diagnostician import CachedDiagnosis
from healer.knowledge.base import jaccard, signal_to_text, tokenize
from healer.llm.contracts import Diagnosis


@dataclass
class _Entry:
    tokens: set[str]
    text: str
    diagnosis: Diagnosis
    failure_kind: str


class InMemoryKnowledgeBase:
    """A small, deterministic, in-process incident memory."""

    def __init__(self, *, min_score: float = 0.0, require_same_kind: bool = True) -> None:
        self._entries: list[_Entry] = []
        self._min_score = min_score
        self._require_same_kind = require_same_kind

    def __len__(self) -> int:
        return len(self._entries)

    async def lookup(self, signal: Signal) -> CachedDiagnosis | None:
        """Return the most similar stored diagnosis above ``min_score``, else None."""

        if not self._entries:
            return None
        query_tokens = tokenize(signal_to_text(signal))
        kind = signal.failure_kind.value

        best: tuple[float, _Entry] | None = None
        for entry in self._entries:
            # Optionally only match incidents of the same failure kind — a cheap
            # guard against reusing an unrelated fix.
            if self._require_same_kind and entry.failure_kind != kind:
                continue
            score = jaccard(query_tokens, entry.tokens)
            if best is None or score > best[0]:
                best = (score, entry)

        if best is None or best[0] < self._min_score:
            return None
        score, entry = best
        return CachedDiagnosis(diagnosis=entry.diagnosis, score=score, summary=entry.text)

    async def store(self, signal: Signal, diagnosis: Diagnosis) -> None:
        """Persist a failure→diagnosis pair for future reuse."""

        text = signal_to_text(signal)
        self._entries.append(
            _Entry(
                tokens=tokenize(text),
                text=text,
                diagnosis=diagnosis,
                failure_kind=signal.failure_kind.value,
            )
        )
