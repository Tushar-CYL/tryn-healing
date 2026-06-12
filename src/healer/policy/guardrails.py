"""Heal policy and the guardrail evaluator."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from healer.llm.contracts import Diagnosis, FixType

# Fix types that are never auto-applied regardless of policy: they explicitly
# mean "a human must act".
_NON_ACTIONABLE = frozenset({FixType.ESCALATE, FixType.NONE})

# A safe default allow-list: transient-recovery fixes plus parameter correction.
_DEFAULT_ALLOWED = [
    FixType.RETRY,
    FixType.RETRY_WITH_BACKOFF,
    FixType.FIX_PARAMETER,
    FixType.REROUTE,
    FixType.REFRESH_CREDENTIAL,
    FixType.SKIP_STEP,
]


class HealPolicy(BaseModel):
    """Operator-tunable policy controlling autonomous healing (policy-as-code)."""

    model_config = ConfigDict(frozen=True)

    allowed_fix_types: list[FixType] = Field(default_factory=lambda: list(_DEFAULT_ALLOWED))
    min_confidence: float = Field(default=0.6, ge=0.0, le=1.0)
    max_attempts_per_fix_type: int = Field(default=1, ge=1)
    auto_apply: bool = Field(
        default=True,
        description="If False, every fix is escalated for approval (suggest-only mode).",
    )

    @classmethod
    def from_mapping(cls, data: dict[str, Any]) -> HealPolicy:
        return cls.model_validate(data)

    @classmethod
    def from_file(cls, path: str | Path) -> HealPolicy:
        """Load policy from a ``.yaml``/``.yml`` or ``.json`` file.

        YAML requires PyYAML (``pip install "pipeline-mcp[policy]"``); JSON needs
        no extra dependency.
        """

        p = Path(path)
        text = p.read_text(encoding="utf-8")
        if p.suffix.lower() in (".yaml", ".yml"):
            try:
                import yaml
            except ImportError as exc:  # pragma: no cover - dep guard
                raise RuntimeError(
                    'YAML policy needs PyYAML: pip install "pipeline-mcp[policy]"'
                ) from exc
            data = yaml.safe_load(text) or {}
        else:
            data = json.loads(text)
        return cls.from_mapping(data)


class GuardrailDecision(BaseModel):
    """The result of evaluating a diagnosis against the policy."""

    model_config = ConfigDict(frozen=True)

    approved: bool
    requires_approval: bool = False
    reason: str = ""

    @property
    def escalated(self) -> bool:
        """True when the fix was not auto-approved and needs a human."""

        return not self.approved


class Guardrails:
    """Evaluates whether a diagnosed fix may be auto-applied."""

    def __init__(self, policy: HealPolicy | None = None) -> None:
        self._policy = policy or HealPolicy()

    @property
    def policy(self) -> HealPolicy:
        return self._policy

    def evaluate(
        self,
        diagnosis: Diagnosis,
        *,
        attempts_for_fix_type: int = 0,
    ) -> GuardrailDecision:
        """Decide whether ``diagnosis``'s fix may be auto-applied.

        ``attempts_for_fix_type`` is how many times this fix type has already been
        applied to the run — used to stop repeating a fix that didn't work.
        """

        fix = diagnosis.fix_type

        # 1. Explicit human-only outcomes always escalate.
        if fix in _NON_ACTIONABLE:
            return GuardrailDecision(
                approved=False,
                requires_approval=True,
                reason=f"fix_type '{fix.value}' requires human action",
            )

        # 2. Suggest-only mode: never auto-apply.
        if not self._policy.auto_apply:
            return GuardrailDecision(
                approved=False,
                requires_approval=True,
                reason="auto_apply disabled; fix suggested for approval",
            )

        # 3. Allow-list.
        if fix not in self._policy.allowed_fix_types:
            return GuardrailDecision(
                approved=False,
                requires_approval=True,
                reason=f"fix_type '{fix.value}' not in allow-list",
            )

        # 4. Anti-loop / pragmatic auto-rollback: do not repeat a failed fix.
        if attempts_for_fix_type >= self._policy.max_attempts_per_fix_type:
            return GuardrailDecision(
                approved=False,
                requires_approval=True,
                reason=(
                    f"fix_type '{fix.value}' already attempted "
                    f"{attempts_for_fix_type}x without success; escalating"
                ),
            )

        # 5. Confidence gating.
        if diagnosis.confidence < self._policy.min_confidence:
            return GuardrailDecision(
                approved=False,
                requires_approval=True,
                reason=(
                    f"confidence {diagnosis.confidence:.2f} below threshold "
                    f"{self._policy.min_confidence:.2f}; escalating for approval"
                ),
            )

        return GuardrailDecision(approved=True, reason="within policy")
