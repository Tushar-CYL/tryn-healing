import type { RunStatus } from "./api";

/** Status → warm-palette classes + whether it's an "active" pulse state. */
export function statusMeta(status: RunStatus): { cls: string; pulse: boolean; dot: string } {
  switch (status) {
    case "completed":
      return {
        cls: "bg-emerald-50 text-emerald-700 ring-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:ring-emerald-900",
        pulse: false,
        dot: "bg-emerald-500",
      };
    case "failed":
    case "aborted":
      return {
        cls: "bg-red-50 text-red-700 ring-red-200 dark:bg-red-950/40 dark:text-red-300 dark:ring-red-900",
        pulse: false,
        dot: "bg-red-500",
      };
    case "heal_pending":
    case "healing":
    case "resuming":
      return {
        cls: "bg-orange-50 text-orange-700 ring-orange-200 dark:bg-orange-950/40 dark:text-orange-300 dark:ring-orange-900",
        pulse: true,
        dot: "bg-[var(--color-coral)]",
      };
    case "running":
      return {
        cls: "bg-blue-50 text-blue-700 ring-blue-200 dark:bg-blue-950/40 dark:text-blue-300 dark:ring-blue-900",
        pulse: true,
        dot: "bg-blue-500",
      };
    default:
      return {
        cls: "bg-stone-100 text-stone-600 ring-stone-200 dark:bg-stone-800 dark:text-stone-300 dark:ring-stone-700",
        pulse: false,
        dot: "bg-stone-400",
      };
  }
}

export function StatusBadge({ status }: { status: RunStatus }) {
  const m = statusMeta(status);
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset ${m.cls}`}
    >
      <span className="relative flex h-1.5 w-1.5">
        {m.pulse ? (
          <span
            className={`absolute inline-flex h-full w-full animate-ping rounded-full opacity-75 ${m.dot}`}
          />
        ) : null}
        <span className={`relative inline-flex h-1.5 w-1.5 rounded-full ${m.dot}`} />
      </span>
      {status.replace("_", " ")}
    </span>
  );
}

export function Card({
  children,
  className = "",
  animate = true,
}: {
  children: React.ReactNode;
  className?: string;
  animate?: boolean;
}) {
  return (
    <div
      className={`rounded-2xl border border-[var(--color-line)] bg-[var(--color-surface)] shadow-[0_1px_2px_rgba(0,0,0,0.04)] transition-all duration-200 hover:shadow-[0_4px_16px_rgba(0,0,0,0.06)] ${
        animate ? "animate-[var(--animate-fade-up)]" : ""
      } ${className}`}
    >
      {children}
    </div>
  );
}

export function StatTile({
  label,
  value,
  hint,
}: {
  label: string;
  value: React.ReactNode;
  hint?: string;
}) {
  return (
    <Card className="px-5 py-4">
      <div className="text-[11px] font-semibold uppercase tracking-wider text-[var(--color-ink-soft)]">
        {label}
      </div>
      <div className="mt-1 text-2xl font-semibold text-[var(--color-ink)]">{value}</div>
      {hint ? (
        <div className="mt-0.5 text-xs text-[var(--color-ink-soft)]">{hint}</div>
      ) : null}
    </Card>
  );
}
