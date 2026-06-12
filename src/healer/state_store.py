"""Event-sourced state store.

This is the durability backbone of the self-healing backend. It implements four
robustness pillars directly:

* **State integrity** — events are append-only; current state is a *replay*
  projection (:func:`StateStore.project_run_state`). A crash recovers by
  replaying, never by trusting a possibly-half-written mutable row.
* **Reliability / exactly-once** — every event and outbox record carries an
  ``idempotency_key`` with a UNIQUE constraint, so retries and duplicate
  deliveries collapse to a single effect.
* **Ordering** — a per-run monotonic ``seq`` (UNIQUE on ``(run_id, seq)``)
  gives a total order for replay and detects lost-update races.
* **Outbox** — intended side effects are persisted transactionally before they
  run, so a mid-action crash can be recovered without double-applying.

The store speaks async SQLAlchemy 2.0. The dev URL is SQLite (WAL mode for
concurrent readers); switching ``HEALER_DB_URL`` to Postgres is a config change
for everything here *except* the checkpoint upsert, which currently uses a
SQLite-specific ``INSERT ... ON CONFLICT`` (see :meth:`StateStore.save_checkpoint`)
and will need a dialect branch when Postgres support lands.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import (
    JSON,
    DateTime,
    Integer,
    String,
    UniqueConstraint,
    select,
)
from sqlalchemy import (
    event as sa_event,
)
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from healer.models import (
    Checkpoint,
    Event,
    EventType,
    OutboxRecord,
    OutboxStatus,
    RunState,
    RunStatus,
    StepStatus,
    utcnow,
)


class Base(DeclarativeBase):
    pass


class EventRow(Base):
    __tablename__ = "events"
    __table_args__ = (
        UniqueConstraint("run_id", "seq", name="uq_event_run_seq"),
        UniqueConstraint("idempotency_key", name="uq_event_idem"),
    )

    event_id: Mapped[str] = mapped_column(String, primary_key=True)
    run_id: Mapped[str] = mapped_column(String, index=True)
    seq: Mapped[int] = mapped_column(Integer)
    type: Mapped[str] = mapped_column(String)
    step_name: Mapped[str | None] = mapped_column(String, nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    idempotency_key: Mapped[str] = mapped_column(String)
    trace_id: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[Any] = mapped_column(DateTime(timezone=True), default=utcnow)


class CheckpointRow(Base):
    __tablename__ = "checkpoints"
    __table_args__ = (UniqueConstraint("run_id", "step_index", name="uq_ckpt_run_step"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String, index=True)
    step_index: Mapped[int] = mapped_column(Integer)
    context: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[Any] = mapped_column(DateTime(timezone=True), default=utcnow)


class OutboxRow(Base):
    __tablename__ = "outbox"
    __table_args__ = (UniqueConstraint("idempotency_key", name="uq_outbox_idem"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    run_id: Mapped[str] = mapped_column(String, index=True)
    action_type: Mapped[str] = mapped_column(String)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    idempotency_key: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default=OutboxStatus.PENDING.value)
    created_at: Mapped[Any] = mapped_column(DateTime(timezone=True), default=utcnow)


def _enable_sqlite_wal(engine: AsyncEngine) -> None:
    """Turn on WAL + sane durability pragmas for SQLite engines only."""

    if engine.url.get_backend_name() != "sqlite":
        return

    @sa_event.listens_for(engine.sync_engine, "connect")
    def _set_pragmas(dbapi_conn, _record):  # noqa: ANN001
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()


class StateStore:
    """Async, event-sourced persistence for pipeline runs."""

    def __init__(self, db_url: str) -> None:
        self._engine: AsyncEngine = create_async_engine(db_url, future=True)
        _enable_sqlite_wal(self._engine)
        self._session = async_sessionmaker(self._engine, expire_on_commit=False)

    async def init_models(self) -> None:
        """Create tables if they do not exist."""

        async with self._engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    async def dispose(self) -> None:
        await self._engine.dispose()

    # ------------------------------------------------------------------ #
    # Events
    # ------------------------------------------------------------------ #
    async def append_event(self, ev: Event) -> Event:
        """Append an event, assigning the next per-run ``seq``.

        Idempotent: if ``idempotency_key`` already exists the stored event is
        returned unchanged and nothing new is written.
        """

        async with self._session() as session:
            async with session.begin():
                existing = await session.scalar(
                    select(EventRow).where(EventRow.idempotency_key == ev.idempotency_key)
                )
                if existing is not None:
                    return _event_from_row(existing)

                last_seq = await session.scalar(
                    select(EventRow.seq)
                    .where(EventRow.run_id == ev.run_id)
                    .order_by(EventRow.seq.desc())
                    .limit(1)
                )
                next_seq = (last_seq or 0) + 1
                stored = ev.model_copy(update={"seq": next_seq})
                session.add(_row_from_event(stored))
            return stored

    async def get_events(self, run_id: str) -> list[Event]:
        """Return all events for a run in ``seq`` order."""

        async with self._session() as session:
            rows: Sequence[EventRow] = (
                await session.scalars(
                    select(EventRow).where(EventRow.run_id == run_id).order_by(EventRow.seq)
                )
            ).all()
            return [_event_from_row(r) for r in rows]

    async def list_run_ids(self) -> list[str]:
        async with self._session() as session:
            rows = (await session.scalars(select(EventRow.run_id).distinct())).all()
            return list(rows)

    # ------------------------------------------------------------------ #
    # Checkpoints
    # ------------------------------------------------------------------ #
    async def save_checkpoint(self, ckpt: Checkpoint) -> None:
        """Persist (or upsert) a checkpoint for a run+step.

        NOTE: uses SQLite's ``INSERT ... ON CONFLICT`` upsert. Postgres support
        will need a dialect branch (``postgresql.insert``) here.
        """

        async with self._session() as session:
            async with session.begin():
                stmt = sqlite_insert(CheckpointRow).values(
                    run_id=ckpt.run_id,
                    step_index=ckpt.step_index,
                    context=ckpt.context,
                    created_at=ckpt.created_at,
                )
                stmt = stmt.on_conflict_do_update(
                    index_elements=["run_id", "step_index"],
                    set_={"context": ckpt.context, "created_at": ckpt.created_at},
                )
                await session.execute(stmt)

    async def get_latest_checkpoint(self, run_id: str) -> Checkpoint | None:
        async with self._session() as session:
            row = await session.scalar(
                select(CheckpointRow)
                .where(CheckpointRow.run_id == run_id)
                .order_by(CheckpointRow.step_index.desc())
                .limit(1)
            )
            if row is None:
                return None
            return Checkpoint(
                run_id=row.run_id,
                step_index=row.step_index,
                context=dict(row.context or {}),
                created_at=row.created_at,
            )

    # ------------------------------------------------------------------ #
    # Outbox (transactional side effects)
    # ------------------------------------------------------------------ #
    async def enqueue_outbox(self, record: OutboxRecord) -> OutboxRecord:
        """Record an intended side effect. Idempotent on ``idempotency_key``."""

        async with self._session() as session:
            async with session.begin():
                existing = await session.scalar(
                    select(OutboxRow).where(OutboxRow.idempotency_key == record.idempotency_key)
                )
                if existing is not None:
                    return _outbox_from_row(existing)
                session.add(_row_from_outbox(record))
            return record

    async def get_pending_outbox(self) -> list[OutboxRecord]:
        async with self._session() as session:
            rows = (
                await session.scalars(
                    select(OutboxRow).where(OutboxRow.status == OutboxStatus.PENDING.value)
                )
            ).all()
            return [_outbox_from_row(r) for r in rows]

    async def mark_outbox(self, outbox_id: str, status: OutboxStatus) -> None:
        async with self._session() as session:
            async with session.begin():
                row = await session.get(OutboxRow, outbox_id)
                if row is not None:
                    row.status = status.value

    # ------------------------------------------------------------------ #
    # Projection — rebuild current state from the event log
    # ------------------------------------------------------------------ #
    async def project_run_state(self, run_id: str) -> RunState | None:
        """Replay a run's events into a :class:`RunState`."""

        events = await self.get_events(run_id)
        if not events:
            return None
        return reduce_events(events)


# --------------------------------------------------------------------------- #
# Pure projection function (no I/O — trivially unit-testable)
# --------------------------------------------------------------------------- #
def reduce_events(events: list[Event]) -> RunState:
    """Fold an ordered event list into the current :class:`RunState`.

    Pure and deterministic: the same events always produce the same state, which
    is what makes crash recovery and property-based testing possible.
    """

    first = events[0]
    meta = first.payload
    state = RunState(
        run_id=first.run_id,
        pipeline_id=meta.get("pipeline_id", "unknown"),
        pipeline_name=meta.get("pipeline_name", "unknown"),
        total_steps=meta.get("total_steps", 0),
        steps=list(meta.get("steps", [])),
    )
    # Seed every known step as PENDING so the UI can show the full structure
    # even before a step has started.
    for name in state.steps:
        state.step_statuses.setdefault(name, StepStatus.PENDING)

    for ev in events:
        state.last_seq = ev.seq
        state.updated_at = ev.created_at
        et = ev.type

        if et == EventType.RUN_CREATED:
            state.status = RunStatus.PENDING
        elif et == EventType.RUN_STARTED:
            state.status = RunStatus.RUNNING
        elif et == EventType.STEP_STARTED and ev.step_name:
            state.step_statuses[ev.step_name] = StepStatus.RUNNING
        elif et == EventType.STEP_SUCCEEDED and ev.step_name:
            state.step_statuses[ev.step_name] = StepStatus.SUCCEEDED
            state.current_step_index = ev.payload.get("step_index", state.current_step_index) + 1
            state.failed_step = None
            state.last_error = None
        elif et == EventType.STEP_FAILED and ev.step_name:
            state.step_statuses[ev.step_name] = StepStatus.FAILED
            state.failed_step = ev.step_name
            state.last_error = ev.payload.get("error")
            state.status = RunStatus.HEAL_PENDING
        elif et == EventType.CHECKPOINT_SAVED:
            state.last_checkpoint_index = ev.payload.get("step_index")
            if "context" in ev.payload:
                state.context = ev.payload["context"]
        elif et == EventType.HEAL_REQUESTED:
            state.status = RunStatus.HEALING
            state.heal_attempts += 1
        elif et == EventType.HEAL_APPLIED:
            if "context" in ev.payload:
                state.context.update(ev.payload["context"])
        elif et == EventType.HEAL_ROLLBACK:
            # Revert the previously-injected heal context to its snapshot.
            if "context" in ev.payload:
                state.context = dict(ev.payload["context"])
        elif et == EventType.RUN_RESUMED:
            state.status = RunStatus.RESUMING
            if ev.payload.get("step_index") is not None:
                state.current_step_index = ev.payload["step_index"]
        elif et == EventType.RUN_COMPLETED:
            state.status = RunStatus.COMPLETED
        elif et == EventType.RUN_FAILED:
            state.status = RunStatus.FAILED
        elif et == EventType.RUN_ABORTED:
            state.status = RunStatus.ABORTED

        # Leaving RESUMING as soon as the next step starts.
        if et == EventType.STEP_STARTED and state.status == RunStatus.RESUMING:
            state.status = RunStatus.RUNNING

    return state


# --------------------------------------------------------------------------- #
# Row <-> model mappers
# --------------------------------------------------------------------------- #
def _row_from_event(ev: Event) -> EventRow:
    return EventRow(
        event_id=ev.event_id,
        run_id=ev.run_id,
        seq=ev.seq,
        type=ev.type.value,
        step_name=ev.step_name,
        payload=ev.payload,
        idempotency_key=ev.idempotency_key,
        trace_id=ev.trace_id,
        created_at=ev.created_at,
    )


def _event_from_row(row: EventRow) -> Event:
    return Event(
        event_id=row.event_id,
        run_id=row.run_id,
        seq=row.seq,
        type=EventType(row.type),
        step_name=row.step_name,
        payload=dict(row.payload or {}),
        idempotency_key=row.idempotency_key,
        trace_id=row.trace_id,
        created_at=row.created_at,
    )


def _row_from_outbox(rec: OutboxRecord) -> OutboxRow:
    return OutboxRow(
        id=rec.id,
        run_id=rec.run_id,
        action_type=rec.action_type,
        payload=rec.payload,
        idempotency_key=rec.idempotency_key,
        status=rec.status.value,
        created_at=rec.created_at,
    )


def _outbox_from_row(row: OutboxRow) -> OutboxRecord:
    return OutboxRecord(
        id=row.id,
        run_id=row.run_id,
        action_type=row.action_type,
        payload=dict(row.payload or {}),
        idempotency_key=row.idempotency_key,
        status=OutboxStatus(row.status),
        created_at=row.created_at,
    )
