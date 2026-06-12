# pipeline-mcp

**Self-healing pipeline AI agents.** Detect, diagnose, fix and resume failed
pipelines of *any* application — agentic task workflows, CI/CD, or ETL.
Provider-agnostic (bring your own LLM), MCP-native, open source.

> **Status:** the full self-healing backend is implemented and tested (phases
> P0–P8). A pipeline that fails mid-run is automatically detected, diagnosed,
> fixed and resumed from its last checkpoint — with guardrails, an audit trail,
> observability, and a learning knowledge base. The web UI (P10) is next.

## What it does

When a pipeline step fails — a flaky API in an agent task, a CI job, an ETL
stage — the agents:

1. **Detect** the failure and classify it (rate-limit, timeout, auth, bad
   parameter, …), including *predictive* signals before a hard failure.
2. **Diagnose** the root cause through cost-tiered reasoning:
   rule fast-path → knowledge-base cache → cheap LLM → strong LLM.
3. **Guard** the proposed fix (allow-list, confidence threshold, anti-loop,
   policy-as-code) so it is only auto-applied when safe.
4. **Heal & resume** from the last checkpoint — re-running only the failed step,
   never the whole pipeline.
5. **Learn** — the diagnosis is stored so the same failure is fixed for free
   next time.

It integrates two ways: drive a pipeline through an **adapter**, or have an app
**report events** to the HTTP webhook / MCP tools. Either way the healing is
identical.

## Why robustness-first

A self-healing system must **not fail while fixing failures**, and must **never
make things worse**. The backend is built around eight pillars: idempotency /
exactly-once, an event-sourced state machine, async concurrency with
backpressure, fault isolation (circuit breakers + bulkheads), horizontal
scalability, strict typed contracts, security, and OpenTelemetry observability.

## Bring your own model

The LLM layer is provider-agnostic (LiteLLM under the hood). Pick any model via
configuration — no code changes:

```bash
# Local / free (no API key)
HEALER_LLM_PROVIDER=ollama        HEALER_LLM_MODEL=llama3.1
# OpenAI
HEALER_LLM_PROVIDER=openai        HEALER_LLM_MODEL=gpt-4o-mini   OPENAI_API_KEY=...
# Anthropic
HEALER_LLM_PROVIDER=anthropic     HEALER_LLM_MODEL=claude-3-5-sonnet
# Any OpenAI-compatible endpoint (Groq, OpenRouter, local servers)
HEALER_LLM_PROVIDER=openai_compat HEALER_LLM_BASE_URL=http://localhost:11434/v1
```

Most failures never reach a model: the rule fast-path and the knowledge-base
cache resolve common and repeat failures for free.

## Architecture

| Layer | Module | Responsibility |
| --- | --- | --- |
| Contracts | `healer.models` | Pydantic v2: events, run state, checkpoints, outbox |
| State | `healer.state_store` | Event-sourced store (append-only, replay, checkpoints, idempotency, outbox); SQLite-WAL → Postgres-ready |
| Bus | `healer.event_bus` | Bounded async pub/sub with backpressure |
| Orchestrator | `healer.orchestrator` | State machine: run, checkpoint, fail → heal, resume |
| Observability | `healer.observability` | OpenTelemetry traces; `trace_id` correlates everything |
| LLM | `healer.llm` | Provider-agnostic models + structured `Diagnosis` |
| Integration | `healer.integrations`, `healer.api`, `healer.mcp_server` | Adapters, FastAPI webhook, MCP tools |
| Detector | `healer.agents.detector` | Classify failures; predictive anomaly signals |
| Diagnostician | `healer.agents.diagnostician` | Tiered diagnosis (rule → cache → cheap → strong) |
| Healer + Policy | `healer.agents.healer`, `healer.policy` | Guardrails, confidence gating, fix planning, resume |
| Knowledge base | `healer.knowledge` | Learn & reuse past failure → fix pairs |
| Security | `healer.security` | Redaction, hash-chained audit log, RBAC |
| Notifications | `healer.notifications` | Slack/Teams/webhook alerts on escalations |
| Analytics | `healer.analytics` | Heal success rate, MTTR, false-heal rate, tier usage |

## Quickstart

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest                          # full test suite
python scripts/run_demo.py      # end-to-end self-healing demo
```

`run_demo.py` runs the "cheapest flight CCU→BLR" pipeline, fails a step with a
simulated rate-limit, and shows the event timeline, the guardrail decision, an
analytics summary, and a tamper-evident audit trail — no API key required.

## Web dashboard

A React dashboard (in `web/`) shows live runs, the healing trace, a real-time
heal feed (via SSE), and an assistant chat panel.

```powershell
# 1. Start the API (serves REST + the /events SSE stream)
pip install -e ".[server]"
uvicorn healer.api:create_app --factory --reload

# 2. Start the web UI (in another terminal)
cd web
npm install
npm run dev        # http://localhost:5173 (proxies /api -> :8000)
```

## Optional extras

Install only what you use:

```bash
pip install -e ".[llm]"      # LiteLLM + Instructor (bring your own model)
pip install -e ".[otel]"     # OpenTelemetry exporters
pip install -e ".[server]"   # FastAPI + MCP server
pip install -e ".[kb]"       # ChromaDB knowledge base
pip install -e ".[policy]"   # YAML heal policies
```

## License

Apache-2.0.
