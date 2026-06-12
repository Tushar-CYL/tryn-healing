"""GitHub Actions plugin — report a workflow job's outcome to Tryn.

Reads GitHub's standard ``GITHUB_*`` env vars (run id, workflow, job) plus a
``job_status`` (passed from ``${{ job.status }}``). Pair it with the composite
``tryn/plugins/github/action.yml`` so a workflow integrates by adding one step::

    - uses: your-org/tryn-action@v1
      if: always()
      with:
        endpoint: ${{ secrets.TRYN_ENDPOINT }}
        status: ${{ job.status }}
"""

from __future__ import annotations

import os

from tryn.client import TrynClient, get_client


def report_github_job(
    job_status: str | None = None,
    *,
    error: str | None = None,
    client: TrynClient | None = None,
) -> bool:
    """Report the current GitHub Actions job result to Tryn."""

    c = client or get_client()
    run_id = os.getenv("GITHUB_RUN_ID", "gha-run")
    workflow = os.getenv("GITHUB_WORKFLOW", "workflow")
    job = os.getenv("GITHUB_JOB", "job")
    repo = os.getenv("GITHUB_REPOSITORY", "")
    status = (job_status or os.getenv("TRYN_JOB_STATUS", "success")).lower()

    rid = f"gha-{repo}-{run_id}".replace("/", "-")
    if status in ("failure", "failed", "error"):
        event_type = "step_failed"
        payload = {
            "error": error or f"GitHub Actions job '{job}' failed",
            "workflow": workflow,
            "repository": repo,
            "source": "github_actions",
        }
    elif status == "cancelled":
        event_type = "step_failed"
        payload = {"error": "job cancelled", "source": "github_actions"}
    else:
        event_type = "step_succeeded"
        payload = {"workflow": workflow, "source": "github_actions"}

    return c.report(
        rid,
        event_type,
        step_name=job,
        payload=payload,
        idempotency_key=f"{rid}:{job}:{event_type}",
    )
