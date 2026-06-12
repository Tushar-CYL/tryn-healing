"""MCP server — exposes the healer to Model Context Protocol hosts.

Any MCP-capable application (an IDE agent, an orchestration host, OpenClaw-style
tools) can call these tools to start runs, inspect state, report events and read
the event history. The tools are thin wrappers over :class:`HealerService`, so
the MCP surface and the HTTP API share identical behaviour.

``mcp`` is imported lazily inside :func:`build_mcp_server` so the dependency is
only needed when actually running the MCP server (the optional ``server`` extra).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from healer.integrations.base import StepEventIn
from healer.integrations.demo_flight import FlightSearchAdapter
from healer.models import EventType
from healer.runtime import HealerService

if TYPE_CHECKING:  # pragma: no cover
    from mcp.server.fastmcp import FastMCP


def build_mcp_server(service: HealerService | None = None) -> FastMCP:
    """Construct a :class:`FastMCP` server bound to a :class:`HealerService`."""

    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:  # pragma: no cover - dep guard
        raise RuntimeError(
            'MCP is not installed. Install the server extra: pip install "pipeline-mcp[server]"'
        ) from exc

    svc = service or HealerService()
    if not svc.adapter_names():
        svc.register_adapter(FlightSearchAdapter())

    mcp = FastMCP("pipeline-mcp")

    @mcp.tool()
    async def list_adapters() -> list[str]:
        """List the registered pipeline adapters that can be run."""

        return svc.adapter_names()

    @mcp.tool()
    async def start_run(adapter: str, context: dict[str, Any] | None = None) -> dict[str, str]:
        """Start a pipeline run for an adapter; returns the new run id."""

        run_id = await svc.create_adapter_run(adapter, context)
        svc.drive_run_background(run_id, adapter)
        return {"run_id": run_id, "status": "accepted"}

    @mcp.tool()
    async def list_runs() -> list[str]:
        """List all known run ids."""

        return await svc.list_runs()

    @mcp.tool()
    async def get_run(run_id: str) -> dict[str, Any] | None:
        """Get the current projected state of a run, or null if unknown."""

        state = await svc.get_run(run_id)
        return state.model_dump(mode="json") if state else None

    @mcp.tool()
    async def get_run_events(run_id: str) -> list[dict[str, Any]]:
        """Get the full append-only event history of a run."""

        events = await svc.get_events(run_id)
        return [e.model_dump(mode="json") for e in events]

    @mcp.tool()
    async def report_event(
        run_id: str,
        type: EventType,
        idempotency_key: str,
        step_name: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Report an externally-driven pipeline step event (idempotent)."""

        stored = await svc.ingest_event(
            StepEventIn(
                run_id=run_id,
                type=type,
                step_name=step_name,
                payload=payload or {},
                idempotency_key=idempotency_key,
            )
        )
        return {"event_id": stored.event_id, "seq": stored.seq}

    return mcp
