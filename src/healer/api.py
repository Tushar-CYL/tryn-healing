"""FastAPI application — the HTTP integration surface.

Exposes the operations an application (or the future UI) needs:

* ``GET  /health`` / ``GET /ready`` — liveness/readiness probes.
* ``GET  /adapters`` — list registered driven adapters.
* ``POST /adapters/{name}/runs`` — start a driven run (e.g. the demo flight).
* ``POST /ingest`` — reporting webhook: record an externally-driven step event.
* ``GET  /runs`` / ``GET /runs/{run_id}`` / ``GET /runs/{run_id}/events`` — query.

FastAPI is imported lazily (via :func:`create_app`) so the framework is only
required when actually serving HTTP — it stays an optional ``server`` extra.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from healer.integrations.base import StepEventIn
from healer.integrations.demo_flight import FlightSearchAdapter
from healer.runtime import HealerService

if TYPE_CHECKING:  # pragma: no cover
    from fastapi import FastAPI


def _default_service() -> HealerService:
    """Build a fully-wired service so out-of-the-box runs actually self-heal.

    Without a diagnostician the heal hook is a no-op and every failure escalates;
    here we attach the tiered diagnostician (with a learning knowledge base) so
    the demo recovers automatically.
    """

    from healer.agents.diagnostician import Diagnostician
    from healer.knowledge import InMemoryKnowledgeBase

    diagnostician = Diagnostician(cache=InMemoryKnowledgeBase())
    return HealerService(diagnostician=diagnostician)


def _chat_context(state: Any, events: list[Any]) -> str:
    """Compact, grounded text context for the chat LLM."""

    lines = [
        f"run_id: {state.run_id}",
        f"pipeline: {state.pipeline_name}",
        f"status: {state.status.value}",
        f"steps: {state.current_step_index}/{state.total_steps}",
        f"failed_step: {state.failed_step}",
        f"last_error: {state.last_error}",
        f"heal_attempts: {state.heal_attempts}",
    ]
    diag = next((e for e in events if e.type.value == "heal_diagnosed"), None)
    if diag is not None:
        lines.append(
            f"diagnosis: fix={diag.payload.get('fix_type')} "
            f"tier={diag.payload.get('tier')} "
            f"confidence={diag.payload.get('confidence')} "
            f"root_cause={diag.payload.get('root_cause')} "
            f"approved={diag.payload.get('approved')}"
        )
    timeline = " -> ".join(
        e.type.value + (f"({e.step_name})" if e.step_name else "") for e in events
    )
    lines.append(f"timeline: {timeline}")
    return "\n".join(lines)


_TRANSIENT_RE = __import__("re").compile(
    r"(429|rate.?limit|timeout|timed out|temporar|connection|network|5\d\d|unavailable|throttl)",
    __import__("re").IGNORECASE,
)


def _fallback_answer(question: str, state: Any, events: list[Any]) -> str:
    """Deterministic, grounded answer used when no LLM is reachable."""

    q = question.lower()
    diag = next((e for e in events if e.type.value == "heal_diagnosed"), None)

    if any(w in q for w in ("transient", "retry", "temporary", "recoverable")):
        if state.heal_attempts == 0 and not state.failed_step:
            return "This run had no failure, so there is nothing to classify."
        transient = bool(_TRANSIENT_RE.search(state.last_error or "")) or (
            diag is not None and diag.payload.get("is_transient") is True
        )
        return (
            f"Yes — this is a transient failure ({state.last_error}). The healer "
            "treats it as safe to retry, which is why it applied a backoff-and-retry fix."
            if transient
            else f"No — this failure ({state.last_error}) does not look transient; "
            "it would need a targeted fix or human review."
        )

    if any(w in q for w in ("what fix", "fix", "heal", "applied", "remediat")):
        if diag is not None:
            return (
                f"The diagnostician chose '{diag.payload.get('fix_type')}' via the "
                f"{diag.payload.get('tier')} tier (confidence {diag.payload.get('confidence')}). "
                f"The run is now '{state.status.value}' after {state.heal_attempts} attempt(s)."
            )
        return (
            f"The healer ran {state.heal_attempts} attempt(s); the run is '{state.status.value}'."
            if state.heal_attempts
            else "No fix was needed for this run."
        )

    if any(w in q for w in ("why", "fail", "fault", "wrong", "error", "cause")):
        return (
            f"Step '{state.failed_step}' failed: {state.last_error}."
            if state.failed_step
            else "This run did not record a failure."
        )

    if any(w in q for w in ("activity", "status", "what happen", "summary", "explain")):
        n_steps = state.total_steps
        return (
            f"Run {state.run_id} ('{state.pipeline_name}') is {state.status.value}. "
            f"It completed {state.current_step_index}/{n_steps} steps with "
            f"{state.heal_attempts} heal attempt(s)"
            + (f"; it last failed at '{state.failed_step}'." if state.failed_step else ".")
        )

    return (
        f"Run {state.run_id} is '{state.status.value}' "
        f"({state.current_step_index}/{state.total_steps} steps, {state.heal_attempts} heal(s)). "
        "Ask about the failure, the fix applied, or whether it was transient."
    )


def create_app(service: HealerService | None = None) -> FastAPI:
    """Build the FastAPI app bound to a :class:`HealerService`.

    If no service is supplied a default one is created and the demo flight
    adapter is registered, so the app is runnable out of the box.
    """

    try:
        from contextlib import asynccontextmanager

        from fastapi import APIRouter, FastAPI, HTTPException
        from fastapi.middleware.cors import CORSMiddleware
        from fastapi.responses import StreamingResponse
    except ImportError as exc:  # pragma: no cover - dep guard
        raise RuntimeError(
            'FastAPI is not installed. Install the server extra: pip install "pipeline-mcp[server]"'
        ) from exc

    svc = service or _default_service()
    if not svc.adapter_names():
        svc.register_adapter(FlightSearchAdapter())

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await svc.start()
        try:
            yield
        finally:
            await svc.stop()

    app = FastAPI(title="pipeline-mcp", version="0.1.0", lifespan=lifespan)
    # The web UI is served from a different origin in dev; allow it to call the
    # API and open the SSE stream. Tighten this in production deployments.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    router = APIRouter()

    @router.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @router.get("/ready")
    async def ready() -> dict[str, str]:
        # Readiness = the store answers a trivial query.
        await svc.list_runs()
        return {"status": "ready"}

    @router.get("/adapters")
    async def adapters() -> dict[str, list[str]]:
        return {"adapters": svc.adapter_names()}

    @router.post("/adapters/{name}/runs", status_code=202)
    async def start_run(name: str, context: dict[str, Any] | None = None) -> dict[str, str]:
        if name not in svc.adapter_names():
            raise HTTPException(status_code=404, detail=f"unknown adapter {name!r}")
        # Create the run, then drive it in the background so the request returns
        # immediately with the run id the caller can poll.
        run_id = await svc.create_adapter_run(name, context)
        svc.drive_run_background(run_id, name)
        return {"run_id": run_id, "status": "accepted"}

    @router.post("/ingest", status_code=201)
    async def ingest(event_in: StepEventIn) -> dict[str, Any]:
        stored = await svc.ingest_event(event_in)
        return {"event_id": stored.event_id, "seq": stored.seq}

    @router.get("/runs")
    async def list_runs() -> dict[str, list[str]]:
        return {"runs": await svc.list_runs()}

    @router.get("/runs-detailed")
    async def runs_detailed() -> dict[str, Any]:
        """Run ids plus their current projected state (for the runs list)."""

        ids = await svc.list_runs()
        out = []
        for rid in ids:
            state = await svc.get_run(rid)
            if state is not None:
                out.append(state.model_dump(mode="json"))
        return {"runs": out}

    @router.get("/metrics")
    async def metrics() -> dict[str, Any]:
        """Aggregate heal analytics across all runs (for the dashboard charts)."""

        from healer.analytics import compute_metrics

        ids = await svc.list_runs()
        runs_events = [await svc.get_events(rid) for rid in ids]
        m = compute_metrics(runs_events)
        data = m.model_dump(mode="json")
        data["heal_success_rate"] = m.heal_success_rate
        data["false_heal_rate"] = m.false_heal_rate
        return data

    @router.get("/runs/{run_id}")
    async def get_run(run_id: str) -> dict[str, Any]:
        state = await svc.get_run(run_id)
        if state is None:
            raise HTTPException(status_code=404, detail="run not found")
        return state.model_dump(mode="json")

    @router.get("/runs/{run_id}/events")
    async def get_events(run_id: str) -> dict[str, Any]:
        events = await svc.get_events(run_id)
        return {"events": [e.model_dump(mode="json") for e in events]}
    @router.post("/runs/{run_id}/chat")
    async def chat(run_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Answer a question about a run.

        Builds a grounded prompt from the run's state + events and asks the
        configured LLM. If no model is reachable (e.g. local Ollama not running),
        falls back to a deterministic, grounded answer so the chat always works.
        """

        question = str(body.get("question", "")).strip()
        if not question:
            raise HTTPException(status_code=422, detail="question is required")

        state = await svc.get_run(run_id)
        if state is None:
            raise HTTPException(status_code=404, detail="run not found")
        events = await svc.get_events(run_id)
        context = _chat_context(state, events)

        # Try the configured LLM; fall back to a grounded local answer on failure.
        try:
            from healer.llm import ChatMessage, Role, get_provider

            provider = get_provider(svc.settings)
            messages = [
                ChatMessage(
                    role=Role.SYSTEM,
                    content=(
                        "You are PipelineHealer's assistant. Answer the user's question "
                        "about this pipeline run concisely (2-3 sentences) using ONLY the "
                        "provided run context. If the context lacks the answer, say so."
                    ),
                ),
                ChatMessage(
                    role=Role.USER,
                    content=f"RUN CONTEXT:\n{context}\n\nQUESTION: {question}",
                ),
            ]
            result = await provider.complete(messages, max_tokens=200)
            return {"answer": result.text.strip(), "source": result.provider}
        except Exception:  # noqa: BLE001 - any LLM failure -> graceful fallback
            return {"answer": _fallback_answer(question, state, events), "source": "local"}
    @router.get("/events")
    async def event_stream() -> StreamingResponse:
        """Server-Sent Events stream of live pipeline events for the dashboard."""

        async def gen():
            # An initial comment opens the stream promptly for the browser.
            yield ": connected\n\n"
            async with svc.bus.subscribe() as sub:
                async for ev in sub:
                    yield f"event: {ev.type.value}\ndata: {ev.model_dump_json()}\n\n"

        return StreamingResponse(
            gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    app.include_router(router)
    app.state.service = svc
    return app
