"""Detector tests (P4): failure classification, stuck detection, predictive."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from healer.agents.detector import (
    Detector,
    FailureKind,
    Severity,
    SignalType,
    classify_failure,
)
from healer.models import Event, EventType


def _t(offset: float) -> datetime:
    return datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=offset)


def _ev(type_, seq, *, step=None, payload=None, at=0.0) -> Event:
    return Event(
        run_id="r",
        seq=seq,
        type=type_,
        step_name=step,
        payload=payload or {},
        idempotency_key=f"k{seq}",
        created_at=_t(at),
    )


# --------------------------------------------------------------------------- #
# Classifier
# --------------------------------------------------------------------------- #
def test_classify_by_status_code() -> None:
    assert classify_failure(None, payload={"status_code": 429}) is FailureKind.RATE_LIMIT
    assert classify_failure(None, payload={"status_code": 401}) is FailureKind.AUTH
    assert classify_failure(None, payload={"status_code": 404}) is FailureKind.NOT_FOUND
    assert classify_failure(None, payload={"status_code": 400}) is FailureKind.BAD_PARAMETER
    assert classify_failure(None, payload={"status_code": 503}) is FailureKind.SERVER_ERROR


def test_classify_by_text() -> None:
    assert classify_failure("HTTP 429 Too Many Requests") is FailureKind.RATE_LIMIT
    assert classify_failure("connection reset by peer") is FailureKind.NETWORK
    assert classify_failure("read timed out after 30s") is FailureKind.TIMEOUT
    assert classify_failure("Out of memory") is FailureKind.RESOURCE
    assert classify_failure("missing required field 'date'") is FailureKind.BAD_PARAMETER


def test_classify_hint_wins() -> None:
    # An explicit, valid producer hint takes precedence over text.
    assert classify_failure("some vague text", hint_kind="rate_limit") is FailureKind.RATE_LIMIT
    # An invalid hint is ignored and we fall back to text/unknown.
    assert classify_failure("totally opaque", hint_kind="nonsense") is FailureKind.UNKNOWN


def test_classify_unknown() -> None:
    assert classify_failure("") is FailureKind.UNKNOWN
    assert classify_failure(None) is FailureKind.UNKNOWN


# --------------------------------------------------------------------------- #
# Failure signal
# --------------------------------------------------------------------------- #
def test_detects_step_failure_with_kind() -> None:
    events = [
        _ev(EventType.RUN_CREATED, 1, payload={"total_steps": 2}),
        _ev(EventType.RUN_STARTED, 2),
        _ev(EventType.STEP_STARTED, 3, step="q", at=1),
        _ev(EventType.STEP_FAILED, 4, step="q", payload={"error": "429 rate limited"}, at=2),
    ]
    signals = Detector().inspect(events, now=_t(3))
    failure = next(s for s in signals if s.type == SignalType.STEP_FAILURE)
    assert failure.failure_kind is FailureKind.RATE_LIMIT
    assert failure.severity is Severity.ERROR
    assert failure.is_actionable


def test_repeated_failure_escalates_to_critical() -> None:
    events = [
        _ev(EventType.RUN_CREATED, 1, payload={"total_steps": 1}),
        _ev(EventType.STEP_FAILED, 2, step="q", payload={"error": "boom"}, at=1),
        _ev(EventType.STEP_FAILED, 3, step="q", payload={"error": "boom"}, at=2),
    ]
    signals = Detector(repeated_failure_threshold=2).inspect(events, now=_t(3))
    failure = next(s for s in signals if s.type == SignalType.STEP_FAILURE)
    assert failure.severity is Severity.CRITICAL


# --------------------------------------------------------------------------- #
# Stuck detection
# --------------------------------------------------------------------------- #
def test_detects_stuck_run() -> None:
    events = [
        _ev(EventType.RUN_CREATED, 1, payload={"total_steps": 2}),
        _ev(EventType.RUN_STARTED, 2, at=0),
        _ev(EventType.STEP_STARTED, 3, step="q", at=1),  # started, never finished
    ]
    # 400s later with a 300s deadline -> stuck.
    signals = Detector(stuck_after_seconds=300).inspect(events, now=_t(401))
    stuck = next(s for s in signals if s.type == SignalType.RUN_STUCK)
    assert stuck.failure_kind is FailureKind.TIMEOUT
    assert stuck.is_actionable


def test_running_within_deadline_not_stuck() -> None:
    events = [
        _ev(EventType.RUN_CREATED, 1, payload={"total_steps": 2}),
        _ev(EventType.RUN_STARTED, 2, at=0),
        _ev(EventType.STEP_STARTED, 3, step="q", at=1),
    ]
    signals = Detector(stuck_after_seconds=300).inspect(events, now=_t(60))
    assert not any(s.type == SignalType.RUN_STUCK for s in signals)


# --------------------------------------------------------------------------- #
# Predictive
# --------------------------------------------------------------------------- #
def test_latency_degradation_warning() -> None:
    # Two fast steps (~1s) then a slow one (~10s) -> degraded latency warning.
    events = [
        _ev(EventType.RUN_CREATED, 1, payload={"total_steps": 3}),
        _ev(EventType.STEP_STARTED, 2, step="a", at=0),
        _ev(EventType.STEP_SUCCEEDED, 3, step="a", payload={"step_index": 0}, at=1),
        _ev(EventType.STEP_STARTED, 4, step="b", at=1),
        _ev(EventType.STEP_SUCCEEDED, 5, step="b", payload={"step_index": 1}, at=2),
        _ev(EventType.STEP_STARTED, 6, step="c", at=2),
        _ev(EventType.STEP_SUCCEEDED, 7, step="c", payload={"step_index": 2}, at=12),
    ]
    signals = Detector(latency_degradation_factor=2.0).inspect(events, now=_t(13))
    deg = next(s for s in signals if s.type == SignalType.LATENCY_DEGRADED)
    assert deg.severity is Severity.WARNING
    assert deg.step_name == "c"


def test_error_rate_rising_warning() -> None:
    events = [
        _ev(EventType.RUN_CREATED, 1, payload={"total_steps": 3}),
        _ev(EventType.STEP_FAILED, 2, step="a", payload={"error": "x"}, at=1),
        _ev(EventType.STEP_FAILED, 3, step="b", payload={"error": "y"}, at=2),
    ]
    signals = Detector(error_rate_threshold=2).inspect(events, now=_t(3))
    assert any(s.type == SignalType.ERROR_RATE_RISING for s in signals)


def test_empty_events_no_signals() -> None:
    assert Detector().inspect([]) == []


def test_healthy_run_has_no_actionable_signals() -> None:
    events = [
        _ev(EventType.RUN_CREATED, 1, payload={"total_steps": 1}),
        _ev(EventType.RUN_STARTED, 2, at=0),
        _ev(EventType.STEP_STARTED, 3, step="a", at=0),
        _ev(EventType.STEP_SUCCEEDED, 4, step="a", payload={"step_index": 0}, at=1),
        _ev(EventType.RUN_COMPLETED, 5, at=1),
    ]
    signals = Detector().inspect(events, now=_t(2))
    assert not any(s.is_actionable for s in signals)
