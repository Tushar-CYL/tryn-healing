// Typed client for the pipeline-mcp REST API + SSE event stream.
// In dev, requests go through Vite's proxy ("/api" -> http://localhost:8000).

const BASE = "/api";

export type RunStatus =
  | "pending"
  | "running"
  | "heal_pending"
  | "healing"
  | "resuming"
  | "completed"
  | "failed"
  | "aborted";

export interface RunState {
  run_id: string;
  pipeline_id: string;
  pipeline_name: string;
  status: RunStatus;
  total_steps: number;
  steps: string[];
  current_step_index: number;
  step_statuses: Record<string, string>;
  failed_step: string | null;
  last_error: string | null;
  heal_attempts: number;
  context: Record<string, unknown>;
}

export interface RunEvent {
  event_id: string;
  run_id: string;
  seq: number;
  type: string;
  step_name: string | null;
  payload: Record<string, unknown>;
  trace_id: string | null;
  created_at: string;
}

export interface HealMetrics {
  total_runs: number;
  completed_runs: number;
  failed_runs: number;
  runs_with_heal: number;
  heal_attempts: number;
  heals_applied: number;
  escalations: number;
  false_heals: number;
  tier_counts: Record<string, number>;
  mttr_seconds: number | null;
  heal_success_rate: number;
  false_heal_rate: number;
}

async function getJSON<T>(path: string): Promise<T> {
  const res = await fetch(`${BASE}${path}`);
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json() as Promise<T>;
}

export const api = {
  listAdapters: () => getJSON<{ adapters: string[] }>("/adapters"),
  listRuns: () => getJSON<{ runs: string[] }>("/runs"),
  listRunsDetailed: () => getJSON<{ runs: RunState[] }>("/runs-detailed"),
  metrics: () => getJSON<HealMetrics>("/metrics"),
  getRun: (id: string) => getJSON<RunState>(`/runs/${id}`),
  getEvents: (id: string) => getJSON<{ events: RunEvent[] }>(`/runs/${id}/events`),
  startRun: async (adapter: string) => {
    const res = await fetch(`${BASE}/adapters/${adapter}/runs`, { method: "POST" });
    if (!res.ok) throw new Error(`${res.status}`);
    return res.json() as Promise<{ run_id: string; status: string }>;
  },
  chat: async (runId: string, question: string) => {
    const res = await fetch(`${BASE}/runs/${runId}/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
    });
    if (!res.ok) throw new Error(`${res.status}`);
    return res.json() as Promise<{ answer: string; source: string }>;
  },
};

/** Subscribe to the live SSE event stream. Returns an unsubscribe function. */
export function subscribeEvents(onEvent: (ev: RunEvent) => void): () => void {
  const source = new EventSource(`${BASE}/events`);
  source.onmessage = (e) => {
    try {
      onEvent(JSON.parse(e.data) as RunEvent);
    } catch {
      /* ignore keep-alive comments */
    }
  };
  // Named events (event: <type>) also carry the same JSON in data.
  source.addEventListener("error", () => {
    /* browser auto-reconnects */
  });
  return () => source.close();
}
