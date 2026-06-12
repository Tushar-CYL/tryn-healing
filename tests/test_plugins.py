"""Tests for the Level-3 platform plugins (GitHub Actions, Airflow, generic CI)
and the `tryn` CLI. All use a capturing client — no live server needed."""

from __future__ import annotations

from tryn.client import TrynClient
from tryn.plugins.airflow import tryn_failure_callback, tryn_success_callback
from tryn.plugins.ci import report_ci_event
from tryn.plugins.github_actions import report_github_job


class _Capture(TrynClient):
    def __init__(self) -> None:
        super().__init__(enabled=True)
        self.events: list[dict] = []

    def report(self, run_id, type, *, step_name=None, payload=None, idempotency_key=None):  # noqa: A002
        self.events.append(
            {"run_id": run_id, "type": type, "step": step_name, "payload": payload or {}}
        )
        return True


# --------------------------------------------------------------------------- #
# Generic CI
# --------------------------------------------------------------------------- #
def test_ci_failure_maps_to_step_failed() -> None:
    cap = _Capture()
    report_ci_event(status="failed", run_id="p1", step="build", error="exit 1", client=cap)
    assert cap.events[0]["type"] == "step_failed"
    assert cap.events[0]["step"] == "build"
    assert cap.events[0]["payload"]["error"] == "exit 1"


def test_ci_success_maps_to_step_succeeded() -> None:
    cap = _Capture()
    report_ci_event(status="success", run_id="p1", step="test", client=cap)
    assert cap.events[0]["type"] == "step_succeeded"


def test_ci_reads_env_when_args_missing(monkeypatch) -> None:
    monkeypatch.setenv("CI_PIPELINE_ID", "gl-42")
    monkeypatch.setenv("CI_JOB_NAME", "deploy")
    cap = _Capture()
    report_ci_event(status="failed", client=cap)
    assert cap.events[0]["run_id"] == "gl-42"
    assert cap.events[0]["step"] == "deploy"


# --------------------------------------------------------------------------- #
# GitHub Actions
# --------------------------------------------------------------------------- #
def test_github_failure(monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_RUN_ID", "999")
    monkeypatch.setenv("GITHUB_JOB", "build")
    monkeypatch.setenv("GITHUB_REPOSITORY", "acme/app")
    cap = _Capture()
    report_github_job("failure", client=cap)
    e = cap.events[0]
    assert e["type"] == "step_failed"
    assert e["step"] == "build"
    assert e["payload"]["source"] == "github_actions"
    assert "gha-acme-app-999" == e["run_id"]


def test_github_success(monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_RUN_ID", "1")
    cap = _Capture()
    report_github_job("success", client=cap)
    assert cap.events[0]["type"] == "step_succeeded"


# --------------------------------------------------------------------------- #
# Airflow
# --------------------------------------------------------------------------- #
class _TI:
    dag_id = "etl"
    task_id = "load"
    run_id = "manual__2026"


def test_airflow_failure_callback() -> None:
    cap = _Capture()
    import tryn.client as tclient

    tclient._client = cap  # inject where get_client() reads it
    tryn_failure_callback({"task_instance": _TI(), "exception": RuntimeError("boom")})
    e = cap.events[0]
    assert e["type"] == "step_failed"
    assert e["step"] == "load"
    assert e["payload"]["dag"] == "etl"
    assert "boom" in e["payload"]["error"]


def test_airflow_success_callback() -> None:
    cap = _Capture()
    import tryn.client as tclient

    tclient._client = cap
    tryn_success_callback({"task_instance": _TI()})
    assert cap.events[0]["type"] == "step_succeeded"


def test_airflow_callback_never_raises() -> None:
    # Malformed context must not raise (a callback can't break the DAG).
    import tryn.client as tclient

    tclient._client = _Capture()
    tryn_failure_callback({})  # no task_instance


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def test_cli_report_command(monkeypatch) -> None:
    from tryn import cli

    cap = _Capture()
    monkeypatch.setattr(cli, "init", lambda **_: cap)
    rc = cli.main(["report", "--run", "r9", "--type", "step_failed", "--step", "x", "--error", "e"])
    assert rc == 0
    assert cap.events[0]["run_id"] == "r9"
    assert cap.events[0]["type"] == "step_failed"
