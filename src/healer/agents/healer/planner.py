"""Fix planner — translate a :class:`Diagnosis` into a context patch.

The patch is merged into the run's context on resume. To keep the application's
own context clean and to make heal effects auditable, all healer-injected values
live under the reserved ``_heal`` key. Real adapters can read ``_heal`` to adjust
behaviour (e.g. honour a backoff); the demo simply needs the failed step retried.
"""

from __future__ import annotations

from typing import Any

from healer.llm.contracts import Diagnosis, FixType

#: Reserved context key holding healer-injected fix metadata.
HEAL_KEY = "_heal"


def plan_patch(diagnosis: Diagnosis, *, attempt: int) -> dict[str, Any]:
    """Build the context patch to apply for ``diagnosis`` on resume."""

    fix = diagnosis.fix_type
    params = dict(diagnosis.parameters)
    detail: dict[str, Any] = {
        "fix_type": fix.value,
        "attempt": attempt,
        "params": params,
    }

    if fix in (FixType.RETRY, FixType.RETRY_WITH_BACKOFF):
        detail["backoff_seconds"] = float(params.get("backoff_seconds", 0))
    elif fix == FixType.FIX_PARAMETER:
        # Surface the corrected parameter(s) for the executor to consume.
        detail["parameter_overrides"] = {
            k: v for k, v in params.items() if k not in ("backoff_seconds", "max_retries")
        }
    elif fix == FixType.REROUTE:
        detail["route"] = params.get("route") or params.get("endpoint")
    elif fix == FixType.REFRESH_CREDENTIAL:
        detail["refresh_credential"] = True
    elif fix == FixType.SKIP_STEP:
        detail["skip_step"] = True

    return {HEAL_KEY: detail}
