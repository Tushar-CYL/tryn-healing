"""Knowledge base — the system's memory of past failure→fix pairs.

This is what makes the healer *learn*. Every diagnosis the diagnostician produces
is stored here keyed by the failure's characteristics; when a similar failure
recurs, the diagnostician's **cache tier** (P5) retrieves the past diagnosis and
reuses it — free and instant, with no LLM call.

It plugs in via the :class:`~healer.agents.diagnostician.DiagnosisCache` protocol
(``lookup`` / ``store``). Two implementations are provided:

* :class:`InMemoryKnowledgeBase` — zero-dependency, deterministic token-overlap
  similarity. The default; perfect for tests, demos and small deployments.
* :class:`ChromaKnowledgeBase` — a persistent vector store (optional ``kb``
  extra) for semantic similarity at scale.

Both share :func:`signal_to_text`, so a stored incident and a query are compared
on the same representation.
"""

from healer.knowledge.base import signal_to_text
from healer.knowledge.memory_kb import InMemoryKnowledgeBase

__all__ = ["InMemoryKnowledgeBase", "signal_to_text"]
