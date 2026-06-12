import { useEffect, useState } from "react";
import { api, type HealMetrics, type RunState } from "./api";
import { Card, StatTile, StatusBadge } from "./ui";
import { BarChart, ChartCard, DonutChart, OutcomeBars } from "./Charts";

const TIER_COLORS: Record<string, string> = {
  rule: "#16a34a",
  cache: "#0ea5e9",
  llm_cheap: "#f59e0b",
  llm_strong: "#dc2626",
  fallback: "#64748b",
};

/** Heal Activity view — analytics charts over all runs. */
export function HealActivityView({ refreshKey }: { refreshKey: number }) {
  const [m, setM] = useState<HealMetrics | null>(null);

  useEffect(() => {
    void api.metrics().then(setM).catch(() => setM(null));
  }, [refreshKey]);

  if (!m) {
    return <Card className="p-6 text-sm text-slate-400">Loading metrics…</Card>;
  }

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <StatTile label="Total runs" value={m.total_runs} />
        <StatTile label="Auto-healed" value={m.heals_applied} />
        <StatTile label="Escalations" value={m.escalations} />
        <StatTile
          label="MTTR"
          value={m.mttr_seconds != null ? `${m.mttr_seconds.toFixed(2)}s` : "—"}
        />
      </div>

      <div className="grid grid-cols-1 gap-6 md:grid-cols-3">
        <ChartCard title="Heal success rate">
          <div className="flex justify-center">
            <DonutChart value={m.heal_success_rate} label="recovered" color="#16a34a" />
          </div>
        </ChartCard>

        <ChartCard title="False-heal rate">
          <div className="flex justify-center">
            <DonutChart value={m.false_heal_rate} label="false heals" color="#dc2626" />
          </div>
        </ChartCard>

        <ChartCard title="Run outcomes">
          <OutcomeBars completed={m.completed_runs} failed={m.failed_runs} />
          <div className="mt-4 text-xs text-slate-500">
            {m.runs_with_heal} run(s) needed healing.
          </div>
        </ChartCard>
      </div>

      <ChartCard title="Diagnosis tiers (rule & cache are free — no LLM cost)">
        <BarChart data={m.tier_counts} colors={TIER_COLORS} />
      </ChartCard>
    </div>
  );
}

/** Incidents view — runs that failed or needed healing. */
export function IncidentsView({
  runs,
  onSelect,
}: {
  runs: RunState[];
  onSelect: (id: string) => void;
}) {
  const incidents = runs.filter(
    (r) => r.failed_step || r.heal_attempts > 0 || r.status === "failed"
  );
  if (incidents.length === 0) {
    return (
      <Card className="p-6 text-center text-sm text-[var(--color-ink-soft)]">
        No incidents yet. Run the demo pipeline to generate one.
      </Card>
    );
  }
  return (
    <div className="space-y-2">
      {incidents.map((r) => (
        <Card
          key={r.run_id}
          className="flex cursor-pointer items-center justify-between px-4 py-3 hover:bg-[var(--color-surface-2)]"
        >
          <button onClick={() => onSelect(r.run_id)} className="flex-1 text-left">
            <div className="text-sm font-medium text-[var(--color-ink)]">{r.pipeline_name}</div>
            <div className="font-mono text-xs text-[var(--color-ink-soft)]">{r.run_id}</div>
            {r.failed_step ? (
              <div className="mt-1 text-xs text-red-600 dark:text-red-400">
                failed at {r.failed_step}: {r.last_error}
              </div>
            ) : null}
          </button>
          <div className="flex items-center gap-3">
            <span className="text-xs text-[var(--color-ink-soft)]">{r.heal_attempts} heal(s)</span>
            <StatusBadge status={r.status} />
          </div>
        </Card>
      ))}
    </div>
  );
}

/** Settings view — provider config (read-only display of the BYO-model design). */
export function SettingsView() {
  return (
    <div className="max-w-2xl space-y-6">
      <ChartCard title="AI provider (bring your own model)">
        <p className="mb-3 text-sm text-[var(--color-ink-soft)]">
          The diagnostician is provider-agnostic. Configure via environment
          variables on the backend — no code changes.
        </p>
        <pre className="overflow-auto rounded-xl bg-[#1a1916] p-4 text-xs text-stone-100">
{`HEALER_LLM_PROVIDER=ollama        HEALER_LLM_MODEL=llama3.1
HEALER_LLM_PROVIDER=openai        HEALER_LLM_MODEL=gpt-4o-mini
HEALER_LLM_PROVIDER=anthropic     HEALER_LLM_MODEL=claude-3-5-sonnet
HEALER_LLM_PROVIDER=openai_compat HEALER_LLM_BASE_URL=http://localhost:11434/v1`}
        </pre>
      </ChartCard>
      <ChartCard title="Heal policy">
        <ul className="space-y-1 text-sm text-[var(--color-ink-soft)]">
          <li>• Confidence gating: auto-apply only above threshold (default 0.6)</li>
          <li>• Allow-list: only safe fix types are auto-applied</li>
          <li>• Anti-loop: a fix is never repeated; it escalates instead</li>
          <li>• Every decision is written to a tamper-evident audit log</li>
        </ul>
      </ChartCard>
    </div>
  );
}
