"""Span helpers for pipeline runs and steps.

These context managers wrap a pipeline run (the trace) and each step (a span).
They are *always* safe to use: when OpenTelemetry is not installed, or no
provider is configured, they yield ``None`` and do nothing, so call sites stay
clean and unconditional.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from typing import Any

from healer.observability.otel import get_tracer, set_span_attributes


@contextlib.contextmanager
def pipeline_run_span(
    run_id: str,
    pipeline_name: str,
    *,
    attributes: dict[str, Any] | None = None,
) -> Iterator[Any]:
    """Open the top-level span representing a whole pipeline run."""

    tracer = get_tracer()
    if tracer is None:
        yield None
        return
    with tracer.start_as_current_span("pipeline.run") as span:
        set_span_attributes(
            span,
            {
                "pipeline.run_id": run_id,
                "pipeline.name": pipeline_name,
                **(attributes or {}),
            },
        )
        yield span


@contextlib.contextmanager
def step_span(
    run_id: str,
    step_name: str,
    step_index: int,
    *,
    attributes: dict[str, Any] | None = None,
) -> Iterator[Any]:
    """Open a child span representing a single step execution."""

    tracer = get_tracer()
    if tracer is None:
        yield None
        return
    with tracer.start_as_current_span(f"pipeline.step.{step_name}") as span:
        set_span_attributes(
            span,
            {
                "pipeline.run_id": run_id,
                "pipeline.step.name": step_name,
                "pipeline.step.index": step_index,
                **(attributes or {}),
            },
        )
        yield span


def record_exception(span: Any, exc: BaseException) -> None:
    """Attach an exception to a span and mark it errored (no-op if None)."""

    if span is None:
        return
    span.record_exception(exc)
    try:
        from opentelemetry.trace import Status, StatusCode

        span.set_status(Status(StatusCode.ERROR, str(exc)))
    except ImportError:  # pragma: no cover - dep guard
        pass
