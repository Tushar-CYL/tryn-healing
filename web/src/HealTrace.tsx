import type { RunEvent } from "./api";

// Maps the run's events to the numbered healing-trace steps, mirroring the
// IDAP "how it's computed" step list: detected → diagnosed → applied → resumed.
const TRACE_LABELS: Record<string, string> = {
  step_failed: "Detected failure",
  heal_requested: "Healing requested",
  heal_diagnosed: "Diagnosed root cause",
  heal_applied: "Fix applied",
  run_resumed: "Resumed from checkpoint",
  run_completed: "Recovered ✓",
  run_failed: "Escalated to human",
};

export function HealTrace({ events }: { events: RunEvent[] }) {
  const trace = events.filter((e) => e.type in TRACE_LABELS);
  if (trace.length === 0) {
    return (
      <p className="text-sm text-[var(--color-ink-soft)]">
        No healing activity for this run.
      </p>
    );
  }

  return (
    <ol className="relative space-y-4 pl-2">
      {/* vertical connector line */}
      <span className="absolute left-[18px] top-2 bottom-2 w-px bg-[var(--color-line)]" />
      {trace.map((ev, i) => {
        const diag = ev.type === "heal_diagnosed";
        const solved = ev.type === "run_completed";
        const failed = ev.type === "run_failed";
        return (
          <li
            key={ev.event_id}
            className="relative flex gap-3 animate-[var(--animate-fade-up)]"
            style={{ animationDelay: `${i * 70}ms` }}
          >
            <span
              className={`z-10 flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-xs font-semibold ring-4 ring-[var(--color-surface)] ${
                solved
                  ? "bg-emerald-500 text-white"
                  : failed
                    ? "bg-red-500 text-white"
                    : "bg-[var(--color-coral)] text-white"
              }`}
            >
              {solved ? "✓" : i + 1}
            </span>
            <div className="min-w-0 pt-0.5">
              <div className="text-sm font-medium text-[var(--color-ink)]">
                {TRACE_LABELS[ev.type]}
                {ev.step_name ? (
                  <span className="text-[var(--color-ink-soft)]"> · {ev.step_name}</span>
                ) : null}
              </div>
              {diag ? (
                <div className="mt-1 flex flex-wrap items-center gap-1.5 font-mono text-xs text-[var(--color-ink-soft)]">
                  <span className="rounded bg-[var(--color-surface-2)] px-1.5 py-0.5">
                    fix={String(ev.payload.fix_type)}
                  </span>
                  <span className="rounded bg-[var(--color-surface-2)] px-1.5 py-0.5">
                    tier={String(ev.payload.tier)}
                  </span>
                  <span className="rounded bg-[var(--color-surface-2)] px-1.5 py-0.5">
                    conf={String(ev.payload.confidence)}
                  </span>
                  {ev.payload.approved ? (
                    <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300">
                      solved
                    </span>
                  ) : (
                    <span className="rounded bg-orange-100 px-1.5 py-0.5 text-orange-700 dark:bg-orange-950 dark:text-orange-300">
                      escalated
                    </span>
                  )}
                </div>
              ) : null}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
