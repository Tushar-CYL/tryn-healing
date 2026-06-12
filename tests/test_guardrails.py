"""Guardrail tests (P6): allow-list, confidence gating, anti-loop, policy load."""

from __future__ import annotations

import json

from healer.llm.contracts import Diagnosis, FixType
from healer.policy import Guardrails, HealPolicy


def _diag(fix: FixType, confidence: float = 0.9) -> Diagnosis:
    return Diagnosis(
        root_cause="x", fix_type=fix, confidence=confidence, reasoning="y"
    )


def test_approves_allowed_high_confidence_fix() -> None:
    decision = Guardrails().evaluate(_diag(FixType.RETRY_WITH_BACKOFF, 0.9))
    assert decision.approved
    assert not decision.requires_approval


def test_escalate_fix_type_is_never_auto_applied() -> None:
    decision = Guardrails().evaluate(_diag(FixType.ESCALATE, 0.99))
    assert not decision.approved
    assert decision.requires_approval


def test_none_fix_type_escalates() -> None:
    assert not Guardrails().evaluate(_diag(FixType.NONE, 0.99)).approved


def test_low_confidence_escalates() -> None:
    decision = Guardrails(HealPolicy(min_confidence=0.7)).evaluate(
        _diag(FixType.RETRY, 0.5)
    )
    assert not decision.approved
    assert "confidence" in decision.reason


def test_not_in_allow_list_escalates() -> None:
    policy = HealPolicy(allowed_fix_types=[FixType.RETRY])
    decision = Guardrails(policy).evaluate(_diag(FixType.REROUTE, 0.9))
    assert not decision.approved
    assert "allow-list" in decision.reason


def test_anti_loop_blocks_repeat_of_same_fix() -> None:
    policy = HealPolicy(max_attempts_per_fix_type=1)
    g = Guardrails(policy)
    # First attempt (0 prior) approved; second (1 prior) escalates.
    assert g.evaluate(_diag(FixType.RETRY, 0.9), attempts_for_fix_type=0).approved
    blocked = g.evaluate(_diag(FixType.RETRY, 0.9), attempts_for_fix_type=1)
    assert not blocked.approved
    assert "already attempted" in blocked.reason


def test_suggest_only_mode_never_auto_applies() -> None:
    policy = HealPolicy(auto_apply=False)
    decision = Guardrails(policy).evaluate(_diag(FixType.RETRY, 0.99))
    assert not decision.approved
    assert decision.requires_approval


def test_policy_from_mapping() -> None:
    policy = HealPolicy.from_mapping(
        {"min_confidence": 0.8, "allowed_fix_types": ["retry", "retry_with_backoff"]}
    )
    assert policy.min_confidence == 0.8
    assert FixType.RETRY in policy.allowed_fix_types
    assert FixType.REROUTE not in policy.allowed_fix_types


def test_policy_from_json_file(tmp_path) -> None:
    path = tmp_path / "policy.json"
    path.write_text(json.dumps({"min_confidence": 0.5, "auto_apply": False}))
    policy = HealPolicy.from_file(path)
    assert policy.min_confidence == 0.5
    assert policy.auto_apply is False
