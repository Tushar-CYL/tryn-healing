"""Security tests (P8): redaction, immutable audit chain, RBAC."""

from __future__ import annotations

import pytest

from healer.security import (
    RBAC,
    AccessDenied,
    Action,
    AuditLog,
    Role,
    redact,
    redact_text,
)


# --------------------------------------------------------------------------- #
# Redaction
# --------------------------------------------------------------------------- #
def test_redact_masks_sensitive_keys() -> None:
    data = {"api_key": "secret123", "user": "alice", "nested": {"password": "p"}}
    out = redact(data)
    assert out["api_key"] == "***REDACTED***"
    assert out["nested"]["password"] == "***REDACTED***"
    assert out["user"] == "alice"


def test_redact_masks_secret_value_patterns() -> None:
    assert "***REDACTED***" in redact_text("token is Bearer abc.def.ghi")
    assert "***REDACTED***" in redact_text("key sk-ABCDEFGHIJKLMNOP1234567890")
    assert "AKIA" not in redact_text("AKIAIOSFODNN7EXAMPLE")


def test_redact_preserves_structure_and_nonsecrets() -> None:
    data = {"items": [{"name": "ok"}, {"secret": "x"}], "count": 2}
    out = redact(data)
    assert out["count"] == 2
    assert out["items"][0]["name"] == "ok"
    assert out["items"][1]["secret"] == "***REDACTED***"


# --------------------------------------------------------------------------- #
# Audit log
# --------------------------------------------------------------------------- #
def test_audit_chain_links_and_verifies() -> None:
    log = AuditLog()
    log.record(actor="agent", action="diagnose", run_id="r1")
    log.record(actor="agent", action="apply_fix", run_id="r1")
    assert log.verify()
    entries = log.entries("r1")
    assert len(entries) == 2
    assert entries[1].prev_hash == entries[0].entry_hash


def test_audit_redacts_details() -> None:
    log = AuditLog()
    entry = log.record(actor="a", action="x", details={"api_key": "leak"})
    assert entry.details["api_key"] == "***REDACTED***"


def test_audit_detects_tampering() -> None:
    log = AuditLog()
    log.record(actor="a", action="one")
    log.record(actor="a", action="two")
    # Tamper with a stored entry's details (bypassing the API).
    object.__setattr__(log._entries[0], "details", {"tampered": True})
    assert log.verify() is False


# --------------------------------------------------------------------------- #
# RBAC
# --------------------------------------------------------------------------- #
def test_viewer_can_only_view() -> None:
    rbac = RBAC()
    assert rbac.can(Role.VIEWER, Action.VIEW_RUN)
    assert not rbac.can(Role.VIEWER, Action.START_RUN)


def test_operator_can_approve_fix() -> None:
    rbac = RBAC()
    assert rbac.can(Role.OPERATOR, Action.APPROVE_FIX)


def test_service_role_cannot_approve_or_edit_policy() -> None:
    rbac = RBAC()
    assert rbac.can(Role.SERVICE, Action.START_RUN)
    assert not rbac.can(Role.SERVICE, Action.APPROVE_FIX)
    assert not rbac.can(Role.SERVICE, Action.EDIT_POLICY)


def test_admin_can_do_everything() -> None:
    rbac = RBAC()
    assert all(rbac.can(Role.ADMIN, a) for a in Action)


def test_require_raises_access_denied() -> None:
    rbac = RBAC()
    with pytest.raises(AccessDenied):
        rbac.require(Role.VIEWER, Action.EDIT_POLICY, principal="bob")
