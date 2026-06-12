"""HTTP API tests (P3) using FastAPI's TestClient.

The driven-run endpoint executes in the background, so these tests assert the
HTTP surface (status codes, run creation, querying, idempotent ingest) rather
than background completion — full heal completion is proven deterministically in
``test_integration.py`` at the service level.
"""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from healer.api import create_app  # noqa: E402
from healer.event_bus import EventBus  # noqa: E402
from healer.runtime import HealerService  # noqa: E402
from healer.state_store import StateStore  # noqa: E402


def _client() -> TestClient:
    svc = HealerService(store=StateStore("sqlite+aiosqlite:///:memory:"), bus=EventBus())
    return TestClient(create_app(svc))


def test_health_and_ready() -> None:
    with _client() as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get("/ready").json() == {"status": "ready"}


def test_adapters_lists_demo_flight() -> None:
    with _client() as client:
        body = client.get("/adapters").json()
        assert "demo_flight" in body["adapters"]


def test_start_run_creates_and_is_queryable() -> None:
    with _client() as client:
        resp = client.post("/adapters/demo_flight/runs", json={"from": "CCU"})
        assert resp.status_code == 202
        run_id = resp.json()["run_id"]
        assert run_id

        # The run is created synchronously before background execution.
        listed = client.get("/runs").json()["runs"]
        assert run_id in listed

        state = client.get(f"/runs/{run_id}").json()
        assert state["pipeline_name"] == "cheapest-flight-CCU-BLR"


def test_start_run_unknown_adapter_404() -> None:
    with _client() as client:
        assert client.post("/adapters/nope/runs").status_code == 404


def test_get_unknown_run_404() -> None:
    with _client() as client:
        assert client.get("/runs/missing").status_code == 404


def test_ingest_webhook_is_idempotent() -> None:
    with _client() as client:
        event = {
            "run_id": "ext_api_1",
            "type": "step_failed",
            "step_name": "send_email",
            "payload": {"error": "smtp timeout"},
            "idempotency_key": "ext_api_1:send_email:fail",
        }
        r1 = client.post("/ingest", json=event)
        r2 = client.post("/ingest", json=event)
        assert r1.status_code == 201
        # Same idempotency key -> same seq, no duplicate row.
        assert r1.json()["seq"] == r2.json()["seq"]

        events = client.get("/runs/ext_api_1/events").json()["events"]
        assert len(events) == 1
        assert events[0]["step_name"] == "send_email"


def test_ingest_rejects_missing_idempotency_key() -> None:
    with _client() as client:
        bad = {"run_id": "x", "type": "step_started"}  # no idempotency_key
        assert client.post("/ingest", json=bad).status_code == 422


def test_cors_headers_present() -> None:
    with _client() as client:
        resp = client.get("/health", headers={"Origin": "http://localhost:5173"})
        assert resp.headers.get("access-control-allow-origin") == "*"


def test_sse_events_route_registered() -> None:
    # The SSE endpoint is registered as a GET route. We assert the route exists
    # rather than consuming the long-lived stream (TestClient cannot cleanly tear
    # down an infinite SSE generator; the stream is exercised under real uvicorn).
    with _client() as client:
        paths = {route.path for route in client.app.routes}
        assert "/events" in paths
