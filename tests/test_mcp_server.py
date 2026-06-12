"""MCP server build test (P3).

A smoke test that the MCP server constructs and registers its tools. The MCP
protocol wiring itself is exercised by the ``mcp`` library; here we assert our
tools are present and bound to a service.
"""

from __future__ import annotations

import pytest

pytest.importorskip("mcp")

from healer.event_bus import EventBus  # noqa: E402
from healer.mcp_server import build_mcp_server  # noqa: E402
from healer.runtime import HealerService  # noqa: E402
from healer.state_store import StateStore  # noqa: E402


async def test_mcp_server_builds_and_exposes_tools() -> None:
    svc = HealerService(store=StateStore("sqlite+aiosqlite:///:memory:"), bus=EventBus())
    server = build_mcp_server(svc)
    assert server is not None

    tools = await server.list_tools()
    names = {t.name for t in tools}
    expected = {
        "list_adapters",
        "start_run",
        "list_runs",
        "get_run",
        "get_run_events",
        "report_event",
    }
    assert expected.issubset(names)
