import { Card } from "./ui";

/** A simple SVG donut showing a single percentage (0..1). */
export function DonutChart({
  value,
  label,
  color = "#2563eb",
}: {
  value: number;
  label: string;
  color?: string;
}) {
  const pct = Math.max(0, Math.min(1, value));
  const r = 52;
  const c = 2 * Math.PI * r;
  const dash = c * pct;

  return (
    <div className="flex flex-col items-center">
      <svg width="140" height="140" viewBox="0 0 140 140">
        <circle cx="70" cy="70" r={r} fill="none" stroke="#e2e8f0" strokeWidth="14" />
        <circle
          cx="70"
          cy="70"
          r={r}
          fill="none"
          stroke={color}
          strokeWidth="14"
          strokeLinecap="round"
          strokeDasharray={`${dash} ${c - dash}`}
          transform="rotate(-90 70 70)"
        />
        <text
          x="70"
          y="70"
          textAnchor="middle"
          dominantBaseline="central"
          className="fill-[var(--color-ink)]"
          fontSize="26"
          fontWeight="600"
        >
          {Math.round(pct * 100)}%
        </text>
      </svg>
      <div className="mt-1 text-sm font-medium text-[var(--color-ink-soft)]">{label}</div>
    </div>
  );
}

/** Horizontal bars for a label→count map (e.g. diagnosis tiers). */
export function BarChart({
  data,
  colors = {},
}: {
  data: Record<string, number>;
  colors?: Record<string, string>;
}) {
  const entries = Object.entries(data);
  const max = Math.max(1, ...entries.map(([, v]) => v));
  if (entries.length === 0) {
    return <p className="text-sm text-[var(--color-ink-soft)]">No data yet.</p>;
  }
  return (
    <div className="space-y-2">
      {entries.map(([k, v]) => (
        <div key={k} className="flex items-center gap-3">
          <div className="w-24 shrink-0 text-right text-xs text-[var(--color-ink-soft)]">{k}</div>
          <div className="h-5 flex-1 rounded bg-[var(--color-surface-2)]">
            <div
              className="h-5 rounded transition-all duration-700"
              style={{
                width: `${(v / max) * 100}%`,
                background: colors[k] ?? "#3b82f6",
              }}
            />
          </div>
          <div className="w-8 text-sm font-medium text-[var(--color-ink)]">{v}</div>
        </div>
      ))}
    </div>
  );
}

/** A small sparkline-style bar series for run outcomes. */
export function OutcomeBars({
  completed,
  failed,
}: {
  completed: number;
  failed: number;
}) {
  const total = Math.max(1, completed + failed);
  return (
    <div>
      <div className="flex h-4 overflow-hidden rounded-full bg-slate-100">
        <div
          className="bg-green-500"
          style={{ width: `${(completed / total) * 100}%` }}
          title={`completed: ${completed}`}
        />
        <div
          className="bg-red-500"
          style={{ width: `${(failed / total) * 100}%` }}
          title={`failed: ${failed}`}
        />
      </div>
      <div className="mt-2 flex justify-between text-xs text-[var(--color-ink-soft)]">
        <span>✅ {completed} completed</span>
        <span>❌ {failed} failed</span>
      </div>
    </div>
  );
}

export function ChartCard({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  return (
    <Card className="p-5">
      <div className="mb-4 text-xs font-semibold uppercase tracking-wider text-[var(--color-ink-soft)]">
        {title}
      </div>
      {children}
    </Card>
  );
}
