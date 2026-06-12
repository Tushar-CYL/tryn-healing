"""Tests for the `tryn` client SDK (Level 1 one-line integration).

The SDK only talks HTTP, so we capture reports with a fake client transport and
also prove the decorator/context-manager semantics (start → success/failure)
without needing a live server.
"""

from __future__ import annotations

import pytest
import tryn
from tryn.client import TrynClient


class _Capture(TrynClient):
    """A TrynClient that records reports instead of sending HTTP."""

    def __init__(self) -> None:
        super().__init__(enabled=True)
        self.events: list[dict] = []

    def report(self, run_id, type, *, step_name=None, payload=None, idempotency_key=None):  # noqa: A002
        self.events.append(
            {"run_id": run_id, "type": type, "step": step_name, "payload": payload or {}}
        )
        return True


def test_heal_decorator_reports_success() -> None:
    cap = _Capture()

    @tryn.heal(run="r1", client=cap)
    def add(a, b):
        return a + b

    assert add(2, 3) == 5
    types = [e["type"] for e in cap.events]
    assert types == ["step_started", "step_succeeded"]
    assert cap.events[0]["step"] == "add"


def test_heal_decorator_reports_failure_and_reraises() -> None:
    cap = _Capture()

    @tryn.heal(run="r2", client=cap)
    def boom():
        raise ValueError("429 rate limited")

    with pytest.raises(ValueError):
        boom()
    types = [e["type"] for e in cap.events]
    assert types == ["step_started", "step_failed"]
    assert "429" in cap.events[1]["payload"]["error"]
    assert cap.events[1]["payload"]["error_type"] == "ValueError"


async def test_heal_decorator_async() -> None:
    cap = _Capture()

    @tryn.heal(run="r3", client=cap)
    async def fetch():
        return "ok"

    assert await fetch() == "ok"
    assert [e["type"] for e in cap.events] == ["step_started", "step_succeeded"]


def test_run_context_manager_reports_lifecycle() -> None:
    cap = _Capture()
    with tryn.run("etl-1", client=cap) as r:
        with r.step("extract"):
            pass
        with r.step("load"):
            pass

    types = [e["type"] for e in cap.events]
    assert types[0] == "run_created"
    assert "run_started" in types
    assert types.count("step_succeeded") == 2
    assert types[-1] == "run_completed"


def test_run_step_failure_is_reported() -> None:
    cap = _Capture()
    with pytest.raises(RuntimeError):
        with tryn.run("etl-2", client=cap) as r:
            with r.step("transform"):
                raise RuntimeError("boom")

    failed = [e for e in cap.events if e["type"] == "step_failed"]
    assert len(failed) == 1
    assert failed[0]["step"] == "transform"


def test_client_is_failsafe_on_network_error() -> None:
    # A bad endpoint must NOT raise from report() (best-effort by default).
    c = TrynClient(endpoint="http://127.0.0.1:0", timeout=0.1)
    assert c.report("r", "step_failed", step_name="x") is False


def test_init_sets_global_client(monkeypatch) -> None:
    monkeypatch.setenv("TRYN_ENDPOINT", "http://example.com:9999")
    c = tryn.init()
    assert c.endpoint == "http://example.com:9999"
    assert tryn.get_client() is c
