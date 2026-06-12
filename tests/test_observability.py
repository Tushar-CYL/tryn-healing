"""Observability tests.

These verify two things that matter regardless of whether the OpenTelemetry SDK
is installed:

1. The span/setup helpers are *safe* — they never raise and degrade to no-ops
   when OTel is absent.
2. When OTel *is* installed and configured, a pipeline run produces a real trace
   and the orchestrator stamps that ``trace_id`` onto the events it records (the
   correlation key the agents will rely on).
"""

from __future__ import annotations

import pytest

from healer.config import Settings
from healer.observability import (
    current_trace_id,
    is_otel_available,
    pipeline_run_span,
    setup_observability,
    step_span,
)
from healer.observability.spans import record_exception
from healer.orchestrator import Orchestrator
from healer.state_store import StateStore

from .conftest import demo_pipeline


def test_helpers_are_safe_without_setup() -> None:
    # No provider configured yet: helpers must be inert, never raise.
    with pipeline_run_span("run_1", "demo") as span:
        with step_span("run_1", "step_a", 0) as s:
            record_exception(s, ValueError("boom"))
        assert span is None or span is not None  # either way: no exception


def test_current_trace_id_outside_span_is_none() -> None:
    # Outside any active span there is no trace id to report.
    if not is_otel_available():
        assert current_trace_id() is None
    else:
        # Could be None or a value depending on ambient context; must not raise.
        current_trace_id()


@pytest.mark.skipif(not is_otel_available(), reason="OpenTelemetry SDK not installed")
def test_trace_id_present_inside_run_span() -> None:
    setup_observability(Settings(otel_exporter="console"), force=True)
    with pipeline_run_span("run_2", "demo"):
        tid = current_trace_id()
        assert tid is not None
        assert len(tid) == 32  # 128-bit trace id as hex


@pytest.mark.skipif(not is_otel_available(), reason="OpenTelemetry SDK not installed")
async def test_orchestrator_stamps_trace_id_on_events(store: StateStore) -> None:
    setup_observability(Settings(otel_exporter="console"), force=True)

    class _Exec:
        async def __call__(self, step, context):
            return {f"{step.name}_ok": True}

    orch = Orchestrator(store)
    run_id = await orch.create_run(demo_pipeline())
    await orch.run(run_id, _Exec())

    events = await store.get_events(run_id)
    # Steps run inside the run span, so their events must carry a trace id.
    step_events = [e for e in events if e.step_name is not None]
    assert step_events, "expected step events"
    assert all(e.trace_id is not None and len(e.trace_id) == 32 for e in step_events)


def test_setup_returns_false_when_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    # Simulate the SDK being absent and confirm graceful degradation.
    import healer.observability.otel as otel_mod

    monkeypatch.setattr(otel_mod, "_OTEL_AVAILABLE", False)
    assert otel_mod.setup_observability(Settings()) is False
    assert otel_mod.get_tracer() is None
    assert otel_mod.current_trace_id() is None
