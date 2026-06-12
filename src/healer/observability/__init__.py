"""OpenTelemetry observability layer.

In a self-healing system, telemetry is not decoration — it is the *evidence* the
agents reason over. Each pipeline run is a **trace**, each step a **span**, and
the ``trace_id`` is the correlation key that later ties a failure to its
diagnosis, heal action, audit record and knowledge-base entry.

This package is intentionally optional and safe-by-default: if the OpenTelemetry
packages (the ``otel`` extra) are not installed, every helper degrades to a
no-op so the rest of the system runs unchanged.
"""

from healer.observability.otel import (
    current_trace_id,
    get_tracer,
    is_otel_available,
    setup_observability,
    shutdown_observability,
)
from healer.observability.spans import pipeline_run_span, step_span

__all__ = [
    "setup_observability",
    "shutdown_observability",
    "get_tracer",
    "current_trace_id",
    "is_otel_available",
    "pipeline_run_span",
    "step_span",
]
