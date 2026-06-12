"""Role-based access control.

A small, explicit authorization model. The interesting healing-specific action is
``APPROVE_FIX`` — when the guardrails escalate a risky fix, only a principal with
that permission may approve it. This keeps autonomous healing accountable: the
agent can act within policy, but stepping outside it requires an authorized human.
"""

from __future__ import annotations

from enum import StrEnum


class Action(StrEnum):
    """Authorizable operations."""

    REGISTER_PIPELINE = "register_pipeline"
    START_RUN = "start_run"
    VIEW_RUN = "view_run"
    INGEST_EVENT = "ingest_event"
    APPROVE_FIX = "approve_fix"      # approve an escalated, risky fix
    EDIT_POLICY = "edit_policy"      # change the heal policy
    ADMIN = "admin"                  # everything


class Role(StrEnum):
    """Coarse roles mapped to action sets."""

    VIEWER = "viewer"
    OPERATOR = "operator"
    ADMIN = "admin"
    SERVICE = "service"  # the healer agent itself (machine principal)


_ROLE_ACTIONS: dict[Role, frozenset[Action]] = {
    Role.VIEWER: frozenset({Action.VIEW_RUN}),
    Role.OPERATOR: frozenset(
        {
            Action.VIEW_RUN,
            Action.START_RUN,
            Action.REGISTER_PIPELINE,
            Action.INGEST_EVENT,
            Action.APPROVE_FIX,
        }
    ),
    Role.ADMIN: frozenset(Action),  # all actions
    # The agent may run/ingest autonomously but cannot approve escalations or
    # change policy — those require a human operator/admin.
    Role.SERVICE: frozenset(
        {Action.VIEW_RUN, Action.START_RUN, Action.INGEST_EVENT}
    ),
}


class AccessDenied(PermissionError):
    """Raised when a principal lacks permission for an action."""


class RBAC:
    """Evaluates whether a role may perform an action."""

    def __init__(self, role_actions: dict[Role, frozenset[Action]] | None = None) -> None:
        self._map = role_actions or _ROLE_ACTIONS

    def can(self, role: Role, action: Action) -> bool:
        allowed = self._map.get(role, frozenset())
        return Action.ADMIN in allowed or action in allowed

    def require(self, role: Role, action: Action, *, principal: str = "?") -> None:
        """Raise :class:`AccessDenied` if ``role`` may not perform ``action``."""

        if not self.can(role, action):
            raise AccessDenied(
                f"principal {principal!r} with role '{role.value}' "
                f"may not perform '{action.value}'"
            )
