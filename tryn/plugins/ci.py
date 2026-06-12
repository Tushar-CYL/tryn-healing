"""Generic CI reporter — connect any CI system by reading standard env vars.

Most CI platforms (GitLab, Jenkins, CircleCI, GitHub) expose the run id, job
name and status via environment variables. This maps them to a Tryn report, so
a pipeline integrates by calling one function (or the ``tryn ci`` CLI) in its
"on failure" / "always" step — no code changes to the build itself.
"""

from __future__ import annotations

import os

from tryn.client import TrynClient, get_client

# Env vars to probe, in priority order, for each field across common CI systems.
_RUN_ID_VARS = [
    "TRYN_RUN_ID",
    "GITHUB_RUN_ID",
    "CI_PIPELINE_ID",  # GitLab
    "BUILD_NUMBER",    # Jenkins
    "CIRCLE_WORKFLOW_ID",
]
_STEP_VARS = [
    "TRYN_STEP",
    "GITHUB_JOB",
    "CI_JOB_NAME",     # GitLab
    "STAGE_NAME",      # Jenkins
    "CIRCLE_JOB",
]


def _first_env(names: list[str], default: str) -> str:
    for n in names:
        v = os.getenv(n)
        if v:
            return v
    return default


def report_ci_event(
    *,
    status: str,
    run_id: str | None = None,
    step: str | None = None,
    error: str | None = None,
    client: TrynClient | None = None,
) -> bool:
    """Report a CI job result to Tryn.

    ``status`` is ``"success"``, ``"failed"``/``"failure"``, or ``"started"``.
    ``run_id`` / ``step`` default to values discovered from CI env vars.
    """

    c = client or get_client()
    rid = run_id or _first_env(_RUN_ID_VARS, "ci-run")
    step_name = step or _first_env(_STEP_VARS, "ci-job")

    s = status.lower()
    if s in ("failed", "failure", "error"):
        event_type = "step_failed"
        payload = {"error": error or "CI job failed", "source": "ci"}
    elif s in ("started", "running"):
        event_type = "step_started"
        payload = {"source": "ci"}
    else:
        event_type = "step_succeeded"
        payload = {"source": "ci"}

    return c.report(
        rid,
        event_type,
        step_name=step_name,
        payload=payload,
        idempotency_key=f"{rid}:{step_name}:{event_type}",
    )
