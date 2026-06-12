"""OpenTelemetry tracer setup and lifecycle.

Configures a global :class:`TracerProvider` with an exporter chosen by
configuration:

* ``console`` (default) — prints spans to stdout. Zero external dependencies, so
  the demo and tests need no collector.
* ``otlp`` — exports over OTLP to a collector / Jaeger / Tempo / Grafana /
  Datadog (vendor-neutral).

Everything here is guarded: if the OpenTelemetry SDK is not installed, the
functions become no-ops and :func:`is_otel_available` returns ``False``. This
keeps observability an *optional* concern that never breaks the core.
"""

from __future__ import annotations

from typing import Any

from healer.config import Settings, get_settings

# Detect the optional dependency once, at import time.
try:  # pragma: no cover - exercised indirectly by availability tests
    from opentelemetry import trace as _trace
    from opentelemetry.sdk.resources import Resource as _Resource
    from opentelemetry.sdk.trace import TracerProvider as _TracerProvider
    from opentelemetry.sdk.trace.export import (
        BatchSpanProcessor as _BatchSpanProcessor,
    )
    from opentelemetry.sdk.trace.export import (
        ConsoleSpanExporter as _ConsoleSpanExporter,
    )
    from opentelemetry.sdk.trace.export import (
        SimpleSpanProcessor as _SimpleSpanProcessor,
    )

    _OTEL_AVAILABLE = True
except ImportError:  # pragma: no cover - dep guard
    _OTEL_AVAILABLE = False

_SERVICE_NAME = "pipeline-mcp"
_PROVIDER_CONFIGURED = False


def is_otel_available() -> bool:
    """True if the OpenTelemetry SDK (the ``otel`` extra) is installed."""

    return _OTEL_AVAILABLE


def _build_exporter(settings: Settings):  # pragma: no cover - thin wiring
    """Return a span exporter for the configured backend."""

    if settings.otel_exporter.lower() == "otlp":
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (
            OTLPSpanExporter,
        )

        return OTLPSpanExporter(endpoint=settings.otel_endpoint) if settings.otel_endpoint else (
            OTLPSpanExporter()
        )
    return _ConsoleSpanExporter()


def setup_observability(settings: Settings | None = None, *, force: bool = False) -> bool:
    """Configure the global tracer provider. Idempotent.

    Returns ``True`` if observability is active, ``False`` if the SDK is absent
    (in which case the system still runs, just untraced).
    """

    global _PROVIDER_CONFIGURED
    if not _OTEL_AVAILABLE:
        return False
    if _PROVIDER_CONFIGURED and not force:
        return True

    settings = settings or get_settings()
    resource = _Resource.create({"service.name": _SERVICE_NAME})
    provider = _TracerProvider(resource=resource)

    # "none" creates spans (so trace_id propagation still works) but exports
    # nothing — useful for demos/CLIs that don't want span output on stdout.
    if settings.otel_exporter.lower() != "none":
        exporter = _build_exporter(settings)
        # OTLP batches for throughput; console uses Simple so spans print promptly.
        processor = (
            _BatchSpanProcessor(exporter)
            if settings.otel_exporter.lower() == "otlp"
            else _SimpleSpanProcessor(exporter)
        )
        provider.add_span_processor(processor)

    _trace.set_tracer_provider(provider)
    _PROVIDER_CONFIGURED = True
    return True


def shutdown_observability() -> None:
    """Flush and tear down the tracer provider (call on graceful shutdown)."""

    global _PROVIDER_CONFIGURED
    if not _OTEL_AVAILABLE:
        return
    provider = _trace.get_tracer_provider()
    shutdown = getattr(provider, "shutdown", None)
    if callable(shutdown):  # pragma: no branch
        shutdown()
    _PROVIDER_CONFIGURED = False


def get_tracer(name: str = _SERVICE_NAME):
    """Return a tracer, or ``None`` if OpenTelemetry is unavailable."""

    if not _OTEL_AVAILABLE:
        return None
    return _trace.get_tracer(name)


def current_trace_id() -> str | None:
    """Return the active span's trace id as a 32-char hex string, or ``None``.

    This is the value propagated onto events so a failure can be correlated with
    everything that happens during its run.
    """

    if not _OTEL_AVAILABLE:
        return None
    span = _trace.get_current_span()
    ctx = span.get_span_context() if span else None
    if ctx is None or not ctx.is_valid:
        return None
    return format(ctx.trace_id, "032x")


def set_span_attributes(span: Any, attributes: dict[str, Any]) -> None:
    """Best-effort set of attributes on a span (no-op if span is None)."""

    if span is None:
        return
    for key, value in attributes.items():
        if value is not None:
            span.set_attribute(key, value)
