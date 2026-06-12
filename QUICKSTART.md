# Tryn — Quickstart

Self-healing for your pipelines. Clone, run one setup command, and connect your
app. **No prior setup needed beyond Python 3.11+ (and Node.js for the dashboard).**

---

## 1. Clone

```bash
git clone https://github.com/<your-org>/tryn.git
cd tryn
```

## 2. Set up (one command)

**Windows (PowerShell):**
```powershell
./setup.ps1
```

**macOS / Linux:**
```bash
chmod +x setup.sh start.sh
./setup.sh
```

This creates a virtual environment, installs the backend + LLM layer, installs
the dashboard, and creates a `.env` you can edit.

## 3. (Optional) Choose your AI model

Tryn fixes most failures with **free rules** (no AI). For novel failures it uses
an LLM — bring your own. Edit `.env`:

```bash
# Local & free (install Ollama, then: ollama pull phi3.5)
HEALER_LLM_PROVIDER=ollama
HEALER_LLM_MODEL=phi3.5

# …or any cloud model
# HEALER_LLM_PROVIDER=openai      HEALER_LLM_MODEL=gpt-4o-mini   OPENAI_API_KEY=sk-...
# HEALER_LLM_PROVIDER=anthropic   HEALER_LLM_MODEL=claude-3-5-sonnet
```

You can skip this entirely — the rule-based healing works with no model at all.

## 4. Start

**Windows:** `./start.ps1`  **macOS / Linux:** `./start.sh`

- Dashboard → **http://localhost:5173**
- API → **http://localhost:8000**

Click **“Run demo pipeline”** to watch a failure get detected, diagnosed, fixed,
and resumed automatically.

---

## 5. Connect your own app

### Option A — Python, one line
```bash
pip install -e .          # exposes the `tryn` client + CLI
```
```python
import tryn
tryn.init("http://localhost:8000")

@tryn.heal(run="checkout")
def charge_payment(order):
    return gateway.charge(order)   # failures auto-report to Tryn
```

Or wrap a whole pipeline:
```python
with tryn.run("nightly-etl") as r:
    with r.step("extract"): ...
    with r.step("load"):    ...
```

### Option B — Any language (HTTP)
```bash
curl -X POST http://localhost:8000/ingest \
  -H "Content-Type: application/json" \
  -d '{"run_id":"order-1","type":"step_failed","step_name":"charge",
       "payload":{"error":"429 rate limited"},"idempotency_key":"order-1:charge:fail"}'
```

### Option C — CI / Airflow (drop-in plugins)
**GitHub Actions** (add to a workflow):
```yaml
- uses: <your-org>/tryn-action@v1
  if: always()
  with:
    endpoint: ${{ secrets.TRYN_ENDPOINT }}
    status: ${{ job.status }}
```
**Any CI (GitLab/Jenkins/CircleCI):**
```bash
tryn ci --status failed --step build --error "exit 1"
```
**Airflow** (in your DAG `default_args`):
```python
from tryn.plugins.airflow import tryn_failure_callback, tryn_success_callback
default_args = {"on_failure_callback": tryn_failure_callback,
                "on_success_callback": tryn_success_callback}
```

---

## 6. Watch it heal

Open the dashboard and select your run to see:

- the **pipeline structure** (each step + status),
- **where it failed** and the exact error,
- **how it was fixed** (which mechanism/tier, the fix, confidence),
- and an **Assistant** you can ask about any incident.

---

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| Dashboard is empty | Make sure the API is running (`http://localhost:8000/health`) and refresh |
| `npm not found` | Install Node.js 18+ for the dashboard (the API works without it) |
| Chat answers are generic | Start a model (e.g. `ollama pull phi3.5`) and set it in `.env` |
| Port already in use | Change the port in `start` scripts (`--port 8001`) |
