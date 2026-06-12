"""Property-based tests for the event-sourcing projection.

These assert invariants that must hold for *any* valid event history — the kind
of correctness guarantee a self-healing core needs. Uses Hypothesis to generate
many random-but-valid step sequences.
"""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from healer.models import Event, EventType, RunStatus
from healer.state_store import reduce_events


def _history(num_steps: int, fail_at: int | None) -> list[Event]:
    """Build a valid event history with ``num_steps`` steps, optionally failing."""

    events: list[Event] = [
        Event(
            run_id="r",
            seq=1,
            type=EventType.RUN_CREATED,
            idempotency_key="created",
            payload={"pipeline_id": "p", "pipeline_name": "n", "total_steps": num_steps},
        ),
        Event(run_id="r", seq=2, type=EventType.RUN_STARTED, idempotency_key="started"),
    ]
    seq = 3
    for i in range(num_steps):
        events.append(
            Event(
                run_id="r",
                seq=seq,
                type=EventType.STEP_STARTED,
                step_name=f"s{i}",
                idempotency_key=f"start-{i}",
                payload={"step_index": i},
            )
        )
        seq += 1
        if fail_at is not None and i == fail_at:
            events.append(
                Event(
                    run_id="r",
                    seq=seq,
                    type=EventType.STEP_FAILED,
                    step_name=f"s{i}",
                    idempotency_key=f"fail-{i}",
                    payload={"step_index": i, "error": "boom"},
                )
            )
            seq += 1
            break
        events.append(
            Event(
                run_id="r",
                seq=seq,
                type=EventType.STEP_SUCCEEDED,
                step_name=f"s{i}",
                idempotency_key=f"ok-{i}",
                payload={"step_index": i},
            )
        )
        seq += 1
    return events


@given(num_steps=st.integers(min_value=1, max_value=12))
def test_all_success_advances_index_to_total(num_steps: int) -> None:
    state = reduce_events(_history(num_steps, fail_at=None))
    # After all steps succeed, the cursor sits at the end and nothing failed.
    assert state.current_step_index == num_steps
    assert state.failed_step is None


@given(
    data=st.integers(min_value=1, max_value=12).flatmap(
        lambda n: st.tuples(st.just(n), st.integers(min_value=0, max_value=n - 1))
    )
)
def test_failure_marks_heal_pending_and_seq_monotonic(data: tuple[int, int]) -> None:
    num_steps, fail_at = data
    events = _history(num_steps, fail_at=fail_at)
    state = reduce_events(events)

    # Invariant 1: a failure always lands in HEAL_PENDING with the failed step.
    assert state.status == RunStatus.HEAL_PENDING
    assert state.failed_step == f"s{fail_at}"

    # Invariant 2: projected last_seq equals the final event's seq (monotonic).
    assert state.last_seq == events[-1].seq
    assert [e.seq for e in events] == sorted(e.seq for e in events)
