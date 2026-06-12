"""The Detector agent.

Given a run's event history (and the current time), the detector produces a list
of :class:`Signal` objects. It is pure analysis over events — no I/O, no state
mutation, no LLM — which keeps it fast and deterministic, and means it can run on
every event or on a periodic sweep.

Three kinds of detection:

* **Failure** — a ``STEP_FAILED`` event becomes a classified :class:`Signal`;
  severity escalates to CRITICAL when the same step has failed repeatedly.
* **Stuck** — a run still ``RUNNING`` whose most recent event is older than a
  deadline is flagged as stuck (a silent hang that emitted no error).
* **Predictive** — rising step latency (vs. the run's own earlier steps) or an
  accumulating error count flags a *degraded* run before it hard-fails.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from healer.agents.detector.classifier import classify_failure
from healer.agents.detector.contracts import (
    FailureKind,
    Severity,
    Signal,
    SignalType,
)
from healer.models import Event, EventType, RunStatus, utcnow
from healer.state_store import reduce_events


def _aware(dt: datetime) -> datetime:
    """Coerce a possibly-naive datetime (e.g. from SQLite) to UTC-aware."""

    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


class Detector:
    """Stateless analyzer that turns events into signals."""

    def __init__(
        self,
        *,
        stuck_after_seconds: float = 300.0,
        latency_degradation_factor: float = 2.0,
        error_rate_threshold: int = 2,
        repeated_failure_threshold: int = 2,
    ) -> None:
        self._stuck_after = timedelta(seconds=stuck_after_seconds)
        self._latency_factor = latency_degradation_factor
        self._error_rate_threshold = error_rate_threshold
        self._repeated_failure_threshold = repeated_failure_threshold

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def inspect(self, events: list[Event], *, now: datetime | None = None) -> list[Signal]:
        """Return all signals derived from a run's event history."""

        if not events:
            return []
        now = now or utcnow()
        signals: list[Signal] = []

        failure = self._latest_failure_signal(events)
        if failure is not None:
            signals.append(failure)

        stuck = self._stuck_signal(events, now)
        if stuck is not None:
            signals.append(stuck)

        signals.extend(self._predictive_signals(events))
        return signals

    # ------------------------------------------------------------------ #
    # Failure detection
    # ------------------------------------------------------------------ #
    def _latest_failure_signal(self, events: list[Event]) -> Signal | None:
        failures = [e for e in events if e.type == EventType.STEP_FAILED]
        if not failures:
            return None
        last = failures[-1]
        kind = classify_failure(
            last.payload.get("error"),
            hint_kind=last.payload.get("kind"),
            payload=last.payload,
        )
        # Count failures of this same step to escalate repeated failures.
        same_step = sum(1 for e in failures if e.step_name == last.step_name)
        severity = (
            Severity.CRITICAL
            if same_step >= self._repeated_failure_threshold
            else Severity.ERROR
        )
        return Signal(
            run_id=last.run_id,
            type=SignalType.STEP_FAILURE,
            severity=severity,
            failure_kind=kind,
            step_name=last.step_name,
            message=last.payload.get("error", "step failed"),
            evidence={"failure_count_for_step": same_step},
            trace_id=last.trace_id,
        )

    # ------------------------------------------------------------------ #
    # Stuck detection
    # ------------------------------------------------------------------ #
    def _stuck_signal(self, events: list[Event], now: datetime) -> Signal | None:
        state = reduce_events(events)
        if state.status != RunStatus.RUNNING:
            return None
        last_event = events[-1]
        age = _aware(now) - _aware(last_event.created_at)
        if age < self._stuck_after:
            return None
        return Signal(
            run_id=state.run_id,
            type=SignalType.RUN_STUCK,
            severity=Severity.ERROR,
            failure_kind=FailureKind.TIMEOUT,
            step_name=state.failed_step,
            message=f"run made no progress for {age.total_seconds():.0f}s",
            evidence={"idle_seconds": age.total_seconds()},
            trace_id=last_event.trace_id,
        )

    # ------------------------------------------------------------------ #
    # Predictive detection
    # ------------------------------------------------------------------ #
    def _predictive_signals(self, events: list[Event]) -> list[Signal]:
        signals: list[Signal] = []

        latency = self._latency_signal(events)
        if latency is not None:
            signals.append(latency)

        rate = self._error_rate_signal(events)
        if rate is not None:
            signals.append(rate)

        return signals

    def _latency_signal(self, events: list[Event]) -> Signal | None:
        """Flag the most recent step if its duration far exceeds the baseline."""

        durations = _step_durations(events)
        if len(durations) < 2:
            return None
        *prior, (last_step, last_dur) = durations
        baseline = sorted(d for _, d in prior)[len(prior) // 2]  # median
        if baseline <= 0 or last_dur < baseline * self._latency_factor:
            return None
        return Signal(
            run_id=events[0].run_id,
            type=SignalType.LATENCY_DEGRADED,
            severity=Severity.WARNING,
            step_name=last_step,
            message=(
                f"step '{last_step}' took {last_dur:.2f}s vs baseline {baseline:.2f}s"
            ),
            evidence={"last_seconds": last_dur, "baseline_seconds": baseline},
            trace_id=events[-1].trace_id,
        )

    def _error_rate_signal(self, events: list[Event]) -> Signal | None:
        """Flag an accumulating error count even if the run hasn't terminated."""

        failures = [e for e in events if e.type == EventType.STEP_FAILED]
        if len(failures) < self._error_rate_threshold:
            return None
        return Signal(
            run_id=events[0].run_id,
            type=SignalType.ERROR_RATE_RISING,
            severity=Severity.WARNING,
            message=f"{len(failures)} failures observed in this run",
            evidence={"failure_count": len(failures)},
            trace_id=events[-1].trace_id,
        )


def _step_durations(events: list[Event]) -> list[tuple[str, float]]:
    """Compute (step_name, seconds) for each step that started and succeeded."""

    started: dict[str, datetime] = {}
    durations: list[tuple[str, float]] = []
    for ev in events:
        if ev.step_name is None:
            continue
        if ev.type == EventType.STEP_STARTED:
            started[ev.step_name] = _aware(ev.created_at)
        elif ev.type == EventType.STEP_SUCCEEDED and ev.step_name in started:
            delta = (_aware(ev.created_at) - started.pop(ev.step_name)).total_seconds()
            durations.append((ev.step_name, max(delta, 0.0)))
    return durations
