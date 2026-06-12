"""ChromaDB-backed knowledge base (optional ``kb`` extra).

A persistent vector store implementing the
:class:`~healer.agents.diagnostician.DiagnosisCache` protocol with semantic
similarity, for deployments where token overlap is too coarse or the incident
history is large. ChromaDB is imported lazily so the dependency is only needed
when this class is actually constructed.

ChromaDB returns a *distance*; we convert it to a ``[0, 1]`` similarity score so
the diagnostician's ``cache_min_score`` threshold means the same thing across
both knowledge-base implementations.
"""

from __future__ import annotations

from healer.agents.detector.contracts import Signal
from healer.agents.diagnostician.diagnostician import CachedDiagnosis
from healer.knowledge.base import signal_to_text
from healer.llm.contracts import Diagnosis


class ChromaKnowledgeBase:
    """Persistent vector-store incident memory."""

    def __init__(
        self,
        *,
        path: str | None = None,
        collection: str = "healer_incidents",
        require_same_kind: bool = True,
    ) -> None:
        try:
            import chromadb
        except ImportError as exc:  # pragma: no cover - dep guard
            raise RuntimeError(
                'ChromaDB is not installed. Install the kb extra: pip install "pipeline-mcp[kb]"'
            ) from exc

        self._client = (
            chromadb.PersistentClient(path=path) if path else chromadb.EphemeralClient()
        )
        self._collection = self._client.get_or_create_collection(
            name=collection, metadata={"hnsw:space": "cosine"}
        )
        self._require_same_kind = require_same_kind
        self._counter = 0

    async def lookup(self, signal: Signal) -> CachedDiagnosis | None:
        text = signal_to_text(signal)
        where = {"failure_kind": signal.failure_kind.value} if self._require_same_kind else None
        result = self._collection.query(
            query_texts=[text],
            n_results=1,
            where=where,
        )
        docs = result.get("documents") or [[]]
        metas = result.get("metadatas") or [[]]
        dists = result.get("distances") or [[]]
        if not docs[0]:
            return None

        diagnosis = Diagnosis.model_validate_json(metas[0][0]["diagnosis_json"])
        # Cosine distance in [0, 2] -> similarity in [0, 1].
        distance = dists[0][0]
        score = max(0.0, 1.0 - distance / 2.0)
        return CachedDiagnosis(diagnosis=diagnosis, score=score, summary=docs[0][0])

    async def store(self, signal: Signal, diagnosis: Diagnosis) -> None:
        text = signal_to_text(signal)
        self._counter += 1
        self._collection.add(
            ids=[f"incident-{self._counter}"],
            documents=[text],
            metadatas=[
                {
                    "failure_kind": signal.failure_kind.value,
                    "diagnosis_json": diagnosis.model_dump_json(),
                }
            ],
        )
