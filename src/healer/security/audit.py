"""Immutable, hash-chained audit log.

Every healing decision and action is recorded here. Each entry includes the hash
of the previous entry, forming a chain: altering or removing any past entry
breaks every subsequent hash, so tampering is detectable (:meth:`AuditLog.verify`).
Payloads are redacted on the way in, so the audit trail itself never stores
secrets.

This is in-memory + append-only for the core; it can be backed by the durable
event store or an external WORM sink in deployment. The contract is what matters.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from healer.models import new_id, utcnow
from healer.security.redaction import redact

_GENESIS = "0" * 64


class AuditEntry(BaseModel):
    """One tamper-evident audit record."""

    model_config = ConfigDict(frozen=True)

    entry_id: str = Field(default_factory=lambda: new_id("aud"))
    seq: int
    actor: str
    action: str
    run_id: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: Any = Field(default_factory=utcnow)
    prev_hash: str = _GENESIS
    entry_hash: str = ""

    def compute_hash(self) -> str:
        """Deterministic SHA-256 over the entry's content + the previous hash."""

        material = {
            "seq": self.seq,
            "actor": self.actor,
            "action": self.action,
            "run_id": self.run_id,
            "details": self.details,
            "created_at": self.created_at.isoformat(),
            "prev_hash": self.prev_hash,
        }
        blob = json.dumps(material, sort_keys=True, default=str).encode("utf-8")
        return hashlib.sha256(blob).hexdigest()


class AuditLog:
    """Append-only, hash-chained, secret-redacting audit log."""

    def __init__(self) -> None:
        self._entries: list[AuditEntry] = []

    def record(
        self,
        *,
        actor: str,
        action: str,
        run_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> AuditEntry:
        """Append a redacted, hash-chained entry and return it."""

        prev_hash = self._entries[-1].entry_hash if self._entries else _GENESIS
        entry = AuditEntry(
            seq=len(self._entries) + 1,
            actor=actor,
            action=action,
            run_id=run_id,
            details=redact(details or {}),
            prev_hash=prev_hash,
        )
        entry = entry.model_copy(update={"entry_hash": entry.compute_hash()})
        self._entries.append(entry)
        return entry

    def entries(self, run_id: str | None = None) -> list[AuditEntry]:
        if run_id is None:
            return list(self._entries)
        return [e for e in self._entries if e.run_id == run_id]

    def verify(self) -> bool:
        """Return True if the chain is intact (no entry altered or removed)."""

        prev = _GENESIS
        for entry in self._entries:
            if entry.prev_hash != prev:
                return False
            if entry.compute_hash() != entry.entry_hash:
                return False
            prev = entry.entry_hash
        return True
