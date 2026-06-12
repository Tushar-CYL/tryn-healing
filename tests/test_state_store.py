"""State-store tests: event sourcing, idempotency, checkpoints, outbox, replay."""

from __future__ import annotations

from healer.models import (
    Checkpoint,
    Event,
    EventType,
    OutboxRecord,
    OutboxStatus,
    RunStatus,
)
from healer.state_store import StateStore, reduce_events


async def _append(store: StateStore, run_id: str, type_: EventType, key: str, **payload) -> Event:
    return await store.append_event(
        Event(run_id=run_id, type=type_, idempotency_key=key, payload=payload)
    )


async def test_append_assigns_monotonic_seq(store: StateStore) -> None:
    run = "run_x"
    a = await _append(store, run, EventType.RUN_CREATED, "k1")
    b = await _append(store, run, EventType.RUN_STARTED, "k2")
    c = await _append(store, run, EventType.STEP_STARTED, "k3")
    assert [a.seq, b.seq, c.seq] == [1, 2, 3]


async def test_append_is_idempotent(store: StateStore) -> None:
    run = "run_idem"
    first = await _append(store, run, EventType.RUN_CREATED, "same-key")
    again = await _append(store, run, EventType.RUN_CREATED, "same-key")
    assert again.seq == first.seq
    events = await store.get_events(run)
    assert len(events) == 1  # the duplicate did not create a second row


async def test_checkpoint_upsert_and_latest(store: StateStore) -> None:
    run = "run_ckpt"
    await store.save_checkpoint(Checkpoint(run_id=run, step_index=1, context={"a": 1}))
    await store.save_checkpoint(Checkpoint(run_id=run, step_index=2, context={"a": 2}))
    # Upsert the same step index — must not duplicate, must overwrite.
    await store.save_checkpoint(Checkpoint(run_id=run, step_index=2, context={"a": 99}))
    latest = await store.get_latest_checkpoint(run)
    assert latest is not None
    assert latest.step_index == 2
    assert latest.context == {"a": 99}


async def test_outbox_idempotent_and_pending(store: StateStore) -> None:
    rec = OutboxRecord(
        run_id="run_obx", action_type="retry", idempotency_key="obx-1", payload={"backoff": 2}
    )
    await store.enqueue_outbox(rec)
    await store.enqueue_outbox(rec)  # duplicate intent collapses
    pending = await store.get_pending_outbox()
    assert len(pending) == 1
    await store.mark_outbox(pending[0].id, OutboxStatus.SENT)
    assert await store.get_pending_outbox() == []


async def test_project_run_state_from_replay(store: StateStore) -> None:
    run = "run_proj"
    await store.append_event(
        Event(
            run_id=run,
            type=EventType.RUN_CREATED,
            idempotency_key="c",
            payload={"pipeline_id": "p1", "pipeline_name": "demo", "total_steps": 2},
        )
    )
    await store.append_event(
        Event(run_id=run, type=EventType.RUN_STARTED, idempotency_key="s")
    )
    await store.append_event(
        Event(
            run_id=run,
            type=EventType.STEP_SUCCEEDED,
            step_name="a",
            idempotency_key="ok0",
            payload={"step_index": 0},
        )
    )
    state = await store.project_run_state(run)
    assert state is not None
    assert state.pipeline_name == "demo"
    assert state.total_steps == 2
    assert state.current_step_index == 1
    assert state.status == RunStatus.RUNNING


def test_reduce_events_is_pure_and_deterministic() -> None:
    events = [
        Event(
            run_id="r",
            seq=1,
            type=EventType.RUN_CREATED,
            idempotency_key="a",
            payload={"pipeline_id": "p", "pipeline_name": "n", "total_steps": 1},
        ),
        Event(run_id="r", seq=2, type=EventType.RUN_STARTED, idempotency_key="b"),
        Event(
            run_id="r",
            seq=3,
            type=EventType.STEP_FAILED,
            step_name="s",
            idempotency_key="c",
            payload={"step_index": 0, "error": "boom"},
        ),
    ]
    s1 = reduce_events(events)
    s2 = reduce_events(events)
    assert s1.model_dump() == s2.model_dump()
    assert s1.status == RunStatus.HEAL_PENDING
    assert s1.failed_step == "s"
    assert s1.last_error == "boom"
