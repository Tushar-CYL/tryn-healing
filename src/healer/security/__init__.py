"""Security utilities: secret redaction, an immutable audit log, and RBAC.

These are the controls that make autonomous healing trustworthy in production:

* :mod:`~healer.security.redaction` — strip secrets from anything that gets
  logged, stored, or sent to a model, so credentials never leak.
* :mod:`~healer.security.audit` — a tamper-evident, append-only record of every
  decision and action, hash-chained so missing or altered entries are
  detectable.
* :mod:`~healer.security.rbac` — role-based authorization so only permitted
  principals can register pipelines or approve risky fixes.
"""

from healer.security.audit import AuditEntry, AuditLog
from healer.security.rbac import RBAC, AccessDenied, Action, Role
from healer.security.redaction import redact, redact_text

__all__ = [
    "redact",
    "redact_text",
    "AuditLog",
    "AuditEntry",
    "RBAC",
    "Role",
    "Action",
    "AccessDenied",
]
