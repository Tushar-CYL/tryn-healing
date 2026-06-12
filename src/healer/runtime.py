"""HealerService — the runtime façade that wires the core together.

A single object that owns the state store, event bus and orchestrator, manages
their lifecycle, and exposes the operations the API and MCP server need. Keeping
this wiring in one place means the transport layers (FastAPI, MCP) stay thin and
the same service can be driven directly from tests without any HTTP.
"""

from __future__ import annotations

import asyncio
from typing import Any

from healer.agents.diagnostician import Diagnostician
from healer.agents.healer import Healer
from healer.config import Settings, get_settings
from healer.event_bus import EventBus
from healer.integrations.base import Adapter, StepEventIn
from healer.models import Event, RunState
from healer.notifications import build_notifier
from healer.notifications.notifier import Notifier
from healer.observability import setup_observability
from healer.orchestrator import HealHook, Orchestrator
from healer.policy import Guardrails
from healer.security import AuditLog
from healer.state_store import StateStore


class HealerService:
    """Owns the core components and exposes high-level operations."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        store: StateStore | None = None,
        bus: EventBus | None = None,
        heal_hook: HealHook | None = None,
        diagnostician: Diagnostician | None = None,
        guardrails: Guardrails | None = None,
        audit: AuditLog | None = None,
        notifier: Notifier | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._store = store or StateStore(self._settings.db_url)
        self._bus = bus or EventBus(maxsize=self._settings.event_bus_maxsize)
        # An audit log is always available; it is tamper-evident and redacting.
        self._audit = audit or AuditLog()
        # Notifier: use the one provided, else build from config (Slack/Teams
        # webhook if HEALER_NOTIFY_WEBHOOK is set, otherwise a no-op).
        self._notifier = notifier or build_notifier(
            self._settings.notify_webhook, min_level=self._settings.notify_min_level
        )

        # If a diagnostician is supplied (and no explicit hook), build a Healer
        # bound to this service's store and use it as the orchestrator's hook —
        # this is what closes the full detect→diagnose→guard→heal loop.
        if heal_hook is None and diagnostician is not None:
            self._healer: Healer | None = Healer(
                self._store,
                diagnostician,
                guardrails=guardrails,
                audit=self._audit,
                notifier=self._notifier,
            )
            heal_hook = self._healer.make_hook()
        else:
            self._healer = None

        orchestrator_kwargs: dict[str, Any] = {
            "max_heal_attempts": self._settings.max_heal_attempts,
        }
        if heal_hook is not None:
            orchestrator_kwargs["heal_hook"] = heal_hook
        # Wire predictive monitoring so a degrading run is assessed between steps.
        if self._healer is not None and self._settings.predictive_healing:
            orchestrator_kwargs["monitor"] = self._healer.make_monitor()
        self._orchestrator = Orchestrator(self._store, self._bus, **orchestrator_kwargs)
        self._adapters: dict[str, Adapter] = {}
        self._background: set[asyncio.Task[Any]] = set()
        self._started = False

    # ------------------------------------------------------------------ #
    # Lifecycle
    # ------------------------------------------------------------------ #
    async def start(self) -> None:
        """Initialise persistence and observability. Idempotent."""

        if self._started:
            return
        await self._store.init_models()
        setup_observability(self._settings)
        self._started = True

    async def stop(self) -> None:
        """Cancel background work and release resources."""

        for task in list(self._background):
            task.cancel()
        for task in list(self._background):
            with _suppress_cancelled():
                await task
        self._background.clear()
        await self._bus.close()
        await self._store.dispose()
        self._started = False

    @property
    def bus(self) -> EventBus:
        return self._bus

    @property
    def settings(self) -> Settings:
        return self._settings

    @property
    def audit(self) -> AuditLog:
        """The tamper-evident audit log of heal decisions for this service."""

        return self._audit

    # ------------------------------------------------------------------ #
    # Adapters (driven integrations)
    # ------------------------------------------------------------------ #
    def register_adapter(self, adapter: Adapter) -> None:
        self._adapters[adapter.name] = adapter

    def adapter_names(self) -> list[str]:
        return sorted(self._adapters)

    async def run_adapter(self, name: str, context: dict[str, Any] | None = None) -> RunState:
        """Create and drive an adapter run to completion (awaits the result)."""

        run_id = await self.create_adapter_run(name, context)
        adapter = self._adapters[name]
        return await self._orchestrator.run(run_id, adapter.build_executor())

    async def create_adapter_run(
        self, name: str, context: dict[str, Any] | None = None
    ) -> str:
        """Create a run for an adapter without executing it; returns the run id."""

        if name not in self._adapters:
            raise KeyError(f"unknown adapter {name!r}")
        adapter = self._adapters[name]
        return await self._orchestrator.create_run(adapter.build_pipeline(), context)

    def start_adapter_run_background(
        self, name: str, context: dict[str, Any] | None = None
    ) -> asyncio.Task[RunState]:
        """Schedule an adapter run as a background task (non-blocking)."""

        task: asyncio.Task[RunState] = asyncio.create_task(self.run_adapter(name, context))
        self._background.add(task)
        task.add_done_callback(self._background.discard)
        return task

    def drive_run_background(self, run_id: str, name: str) -> asyncio.Task[RunState]:
        """Drive an already-created run in the background (non-blocking).

        Used by the API so the request can return the ``run_id`` immediately
        while execution proceeds.
        """

        if name not in self._adapters:
            raise KeyError(f"unknown adapter {name!r}")
        executor = self._adapters[name].build_executor()
        task: asyncio.Task[RunState] = asyncio.create_task(
            self._orchestrator.run(run_id, executor)
        )
        self._background.add(task)
        task.add_done_callback(self._background.discard)
        return task

    # ------------------------------------------------------------------ #
    # Reporting webhook (externally-driven integrations)
    # ------------------------------------------------------------------ #
    async def ingest_event(self, event_in: StepEventIn) -> Event:
        """Persist an externally-reported step event and publish it.

        Idempotent via the store's unique ``idempotency_key`` constraint.
        """

        ev = Event(
            run_id=event_in.run_id,
            type=event_in.type,
            step_name=event_in.step_name,
            payload=event_in.payload,
            idempotency_key=event_in.idempotency_key,
            trace_id=event_in.trace_id,
        )
        stored = await self._store.append_event(ev)
        await self._bus.publish(stored)
        return stored

    # ------------------------------------------------------------------ #
    # Queries
    # ------------------------------------------------------------------ #
    async def list_runs(self) -> list[str]:
        return await self._store.list_run_ids()

    async def get_run(self, run_id: str) -> RunState | None:
        return await self._orchestrator.get_state(run_id)

    async def get_events(self, run_id: str) -> list[Event]:
        return await self._store.get_events(run_id)


class _suppress_cancelled:
    """Context manager that swallows :class:`asyncio.CancelledError`."""

    def __enter__(self) -> None:
        return None

    def __exit__(self, exc_type, exc, tb) -> bool:
        return exc_type is not None and issubclass(exc_type, asyncio.CancelledError)
