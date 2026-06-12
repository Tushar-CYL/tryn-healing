"""Airflow plugin — heal DAG task failures with a drop-in callback.

Add Tryn to a DAG by passing the callbacks in ``default_args`` — no other code
changes::

    from tryn.plugins.airflow import tryn_failure_callback, tryn_success_callback

    default_args = {
        "on_failure_callback": tryn_failure_callback,
        "on_success_callback": tryn_success_callback,
    }

Airflow invokes the callback with a *context* dict; we extract the dag id, task
id and run id and report to Tryn. The callback is defensive: any error inside it
is swallowed so it can never break the DAG.
"""

from __future__ import annotations

from typing import Any

from tryn.client import get_client


def _report_from_context(context: dict[str, Any], event_type: str) -> None:
    try:
        ti = context.get("task_instance") or context.get("ti")
        dag_id = getattr(ti, "dag_id", None) or context.get("dag", "dag")
        task_id = getattr(ti, "task_id", None) or context.get("task", "task")
        run_id = getattr(ti, "run_id", None) or str(context.get("run_id", "airflow-run"))
        exc = context.get("exception")

        rid = f"airflow-{dag_id}-{run_id}"
        payload: dict[str, Any] = {"dag": str(dag_id), "source": "airflow"}
        if event_type == "step_failed":
            payload["error"] = str(exc) if exc else f"task '{task_id}' failed"

        get_client().report(
            rid,
            event_type,
            step_name=str(task_id),
            payload=payload,
            idempotency_key=f"{rid}:{task_id}:{event_type}",
        )
    except Exception:  # noqa: BLE001 - a callback must never break the DAG
        pass


def tryn_failure_callback(context: dict[str, Any]) -> None:
    """Airflow ``on_failure_callback`` — report a failed task to Tryn."""

    _report_from_context(context, "step_failed")


def tryn_success_callback(context: dict[str, Any]) -> None:
    """Airflow ``on_success_callback`` — report a succeeded task to Tryn."""

    _report_from_context(context, "step_succeeded")
