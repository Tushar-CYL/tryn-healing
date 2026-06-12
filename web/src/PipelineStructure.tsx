import type { RunState } from "./api";

// Visual pipeline structure: every step in order, with its status. The failed
// step is highlighted in red; succeeded green; running pulses; pending muted.
const STEP_META: Record<string, { dot: string; ring: string; label: string }> = {
  succeeded: { dot: "bg-emerald-500", ring: "ring-emerald-200 dark:ring-emerald-900", label: "done" },
  failed: { dot: "bg-red-500", ring: "ring-red-300 dark:ring-red-900", label: "failed" },
  running: { dot: "bg-blue-500", ring: "ring-blue-200 dark:ring-blue-900", label: "running" },
  pending: { dot: "bg-stone-300 dark:bg-stone-600", ring: "ring-stone-200 dark:ring-stone-700", label: "pending" },
  skipped: { dot: "bg-amber-400", ring: "ring-amber-200 dark:ring-amber-900", label: "skipped" },
};

export function PipelineStructure({ run }: { run: RunState | null }) {
  if (!run || run.steps.length === 0) {
    return (
      <p className="text-sm text-[var(--color-ink-soft)]">
        Select a run to see its pipeline structure.
      </p>
    );
  }

  return (
    <div className="flex flex-wrap items-stretch gap-2">
      {run.steps.map((name, i) => {
        const status = run.step_statuses[name] ?? "pending";
        const failed = run.failed_step === name || status === "failed";
        const meta = STEP_META[status] ?? STEP_META.pending;
        return (
          <div key={name} className="flex items-center">
            <div
              className={`flex min-w-[120px] flex-col gap-1 rounded-xl border bg-[var(--color-surface)] px-3 py-2 ring-1 ring-inset ${
                failed
                  ? "border-red-300 dark:border-red-900"
                  : "border-[var(--color-line)]"
              } ${meta.ring}`}
            >
              <div className="flex items-center gap-2">
                <span className="relative flex h-2 w-2">
                  {status === "running" ? (
                    <span className={`absolute inline-flex h-full w-full animate-ping rounded-full opacity-70 ${meta.dot}`} />
                  ) : null}
                  <span className={`relative inline-flex h-2 w-2 rounded-full ${meta.dot}`} />
                </span>
                <span className="text-[10px] font-semibold uppercase tracking-wider text-[var(--color-ink-soft)]">
                  step {i + 1}
                </span>
              </div>
              <div className="text-sm font-medium text-[var(--color-ink)]">{name}</div>
              <div
                className={`text-[11px] ${
                  failed ? "text-red-600 dark:text-red-400" : "text-[var(--color-ink-soft)]"
                }`}
              >
                {failed ? "✗ " + meta.label : meta.label}
              </div>
            </div>
            {i < run.steps.length - 1 ? (
              <span className="mx-1 text-[var(--color-ink-soft)]">→</span>
            ) : null}
          </div>
        );
      })}
    </div>
  );
}
