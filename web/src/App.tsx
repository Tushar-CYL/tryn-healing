import { useEffect, useMemo, useState } from "react";
import { api, subscribeEvents, type RunEvent, type RunState } from "./api";
import { Card, StatTile, StatusBadge } from "./ui";
import { HealTrace } from "./HealTrace";
import { ChatPanel } from "./ChatPanel";
import { PipelineStructure } from "./PipelineStructure";
import { MechanismPanel } from "./MechanismPanel";
import { HealActivityView, IncidentsView, SettingsView } from "./Views";

type Tab = "Pipelines" | "Incidents" | "Heal Activity" | "Assistant" | "Settings";
const TABS: Tab[] = ["Pipelines", "Incidents", "Heal Activity", "Assistant", "Settings"];

export function App() {
  const [tab, setTab] = useState<Tab>("Pipelines");
  const [runs, setRuns] = useState<RunState[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [run, setRun] = useState<RunState | null>(null);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [feed, setFeed] = useState<RunEvent[]>([]);
  const [starting, setStarting] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const [dark, setDark] = useState(true);  // dark mode by default

  // Toggle the `.dark` class on <html> for the dark theme.
  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
  }, [dark]);

  // Initial load + live SSE feed (the dashboard's real-time heal stream).
  useEffect(() => {
    void refreshRuns();
    const unsub = subscribeEvents((ev) => {
      setFeed((f) => [ev, ...f].slice(0, 50));
      if (["run_created", "run_completed", "run_failed", "heal_applied"].includes(ev.type)) {
        void refreshRuns();
        setRefreshKey((k) => k + 1);
      }
      if (ev.run_id === selected) void loadRun(selected);
    });
    return unsub;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selected]);

  async function refreshRuns() {
    const { runs: detailed } = await api.listRunsDetailed();
    setRuns(detailed);
    if (!selected && detailed.length) void select(detailed[0].run_id);
  }

  async function loadRun(id: string) {
    const [state, evs] = await Promise.all([api.getRun(id), api.getEvents(id)]);
    setRun(state);
    setEvents(evs.events);
  }

  async function select(id: string) {
    setSelected(id);
    await loadRun(id);
  }

  async function startDemo() {
    setStarting(true);
    try {
      const { run_id } = await api.startRun("demo_flight");
      setTab("Pipelines");
      setTimeout(() => void select(run_id), 500);
      setTimeout(() => {
        void refreshRuns();
        setRefreshKey((k) => k + 1);
      }, 900);
    } finally {
      setStarting(false);
    }
  }

  const stats = useMemo(() => {
    const healed = run && run.heal_attempts > 0 && run.status === "completed";
    return {
      steps: run ? `${run.current_step_index}/${run.total_steps}` : "—",
      heals: run ? String(run.heal_attempts) : "—",
      healed: healed ? "yes" : run ? "no" : "—",
    };
  }, [run]);

  return (
    <div className="min-h-full">
      <header className="sticky top-0 z-20 border-b border-[var(--color-line)] bg-[var(--color-surface)]/80 backdrop-blur-xl">
        <div className="mx-auto flex max-w-7xl items-center gap-4 px-6 py-3">
          <div className="flex items-center gap-2.5">
            <div className="leading-tight">
              <div className="text-[17px] font-semibold tracking-tight text-[var(--color-ink)]">
                Tryn
              </div>
              <div className="text-[10px] uppercase tracking-wider text-[var(--color-ink-soft)]">
                self-healing agents
              </div>
            </div>
          </div>
          <nav className="ml-3 flex flex-wrap gap-1 text-sm">
            {TABS.map((item) => (
              <button
                key={item}
                onClick={() => setTab(item)}
                className={`rounded-lg px-3 py-1.5 transition-colors ${
                  tab === item
                    ? "bg-[var(--color-coral)]/12 font-medium text-[var(--color-coral-600)]"
                    : "text-[var(--color-ink-soft)] hover:bg-[var(--color-surface-2)] hover:text-[var(--color-ink)]"
                }`}
              >
                {item}
              </button>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-2">
            <button
              onClick={() => setDark((d) => !d)}
              title="Toggle theme"
              className="flex h-9 w-9 items-center justify-center rounded-xl border border-[var(--color-line)] text-[var(--color-ink-soft)] transition-colors hover:bg-[var(--color-surface-2)]"
            >
              {dark ? "☀️" : "🌙"}
            </button>
            <button
              onClick={startDemo}
              disabled={starting}
              className="group flex items-center gap-2 rounded-xl bg-[var(--color-coral)] px-4 py-2 text-sm font-medium text-white shadow-sm transition-all hover:bg-[var(--color-coral-600)] hover:shadow-md active:scale-95 disabled:opacity-60"
            >
              {starting ? (
                <svg className="h-4 w-4 animate-spin" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
                  <path d="M21 12a9 9 0 1 1-6.2-8.5" strokeLinecap="round" />
                </svg>
              ) : (
                <span className="transition-transform group-hover:translate-x-0.5">▶</span>
              )}
              {starting ? "Healing…" : "Run demo pipeline"}
            </button>
            <div className="h-9 w-9 rounded-full bg-gradient-to-br from-stone-300 to-stone-400 dark:from-stone-600 dark:to-stone-700" />
          </div>
        </div>
      </header>

      <main key={tab} className="mx-auto max-w-7xl animate-[var(--animate-fade-in)] px-6 py-6">
        {tab === "Heal Activity" ? (
          <HealActivityView refreshKey={refreshKey} />
        ) : tab === "Incidents" ? (
          <IncidentsView
            runs={runs}
            onSelect={(id) => {
              void select(id);
              setTab("Pipelines");
            }}
          />
        ) : tab === "Settings" ? (
          <SettingsView />
        ) : tab === "Assistant" ? (
          <div className="mx-auto h-[600px] max-w-2xl">
            <ChatPanel run={run} events={events} />
          </div>
        ) : (
          <PipelinesView
            runs={runs}
            selected={selected}
            run={run}
            events={events}
            feed={feed}
            stats={stats}
            onSelect={select}
          />
        )}
      </main>
    </div>
  );
}

function PipelinesView({
  runs,
  selected,
  run,
  events,
  feed,
  stats,
  onSelect,
}: {
  runs: RunState[];
  selected: string | null;
  run: RunState | null;
  events: RunEvent[];
  feed: RunEvent[];
  stats: { steps: string; heals: string; healed: string };
  onSelect: (id: string) => void;
}) {
  return (
    <div className="grid grid-cols-12 gap-6">
      <section className="col-span-12 lg:col-span-3">
        <h2 className="mb-2 text-sm font-semibold text-[var(--color-ink-soft)]">
          Pipeline runs
        </h2>
        <div className="space-y-2">
          {runs.length === 0 ? (
            <Card className="px-4 py-6 text-center text-sm text-[var(--color-ink-soft)]">
              No runs yet. Click “Run demo pipeline”.
            </Card>
          ) : (
            runs.map((r) => (
              <button
                key={r.run_id}
                onClick={() => onSelect(r.run_id)}
                className={`flex w-full items-center justify-between gap-2 rounded-xl border px-3 py-2.5 text-left text-sm transition-all hover:-translate-y-px ${
                  r.run_id === selected
                    ? "border-[var(--color-coral)]/40 bg-[var(--color-coral)]/8 shadow-sm"
                    : "border-[var(--color-line)] bg-[var(--color-surface)] hover:bg-[var(--color-surface-2)]"
                }`}
              >
                <span className="truncate font-mono text-xs text-[var(--color-ink-soft)]">
                  {r.run_id}
                </span>
                <StatusBadge status={r.status} />
              </button>
            ))
          )}
        </div>
      </section>

      <section className="col-span-12 space-y-6 lg:col-span-6">
        <div className="grid grid-cols-3 gap-4">
          <StatTile label="Steps" value={stats.steps} />
          <StatTile label="Heal attempts" value={stats.heals} />
          <StatTile
            label="Auto-healed"
            value={stats.healed === "yes" ? "✓ yes" : stats.healed}
          />
        </div>

        <Card className="p-5">
          <div className="mb-4 text-xs font-semibold uppercase tracking-wider text-[var(--color-ink-soft)]">
            Pipeline structure
          </div>
          <PipelineStructure run={run} />
          {run?.failed_step ? (
            <div className="mt-4 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-sm dark:border-red-900 dark:bg-red-950/40">
              <span className="font-medium text-red-700 dark:text-red-300">
                Failed at “{run.failed_step}”
              </span>
              {run.last_error ? (
                <div className="mt-0.5 font-mono text-xs text-red-600 dark:text-red-400">
                  {run.last_error}
                </div>
              ) : null}
            </div>
          ) : null}
        </Card>

        <Card className="p-5">
          <div className="mb-4 flex items-center justify-between">
            <div>
              <div className="text-xs font-semibold uppercase tracking-wider text-[var(--color-ink-soft)]">
                Healing trace
              </div>
              <div className="text-base font-semibold text-[var(--color-ink)]">
                {run ? run.pipeline_name : "Select a run"}
              </div>
            </div>
            {run ? <StatusBadge status={run.status} /> : null}
          </div>
          <HealTrace events={events} />
        </Card>

        <MechanismPanel run={run} events={events} />

        <Card className="p-5">
          <div className="mb-3 flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-[var(--color-ink-soft)]">
            <span className="relative flex h-2 w-2">
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-[var(--color-coral)] opacity-60" />
              <span className="relative inline-flex h-2 w-2 rounded-full bg-[var(--color-coral)]" />
            </span>
            Live heal activity
          </div>
          <div className="max-h-56 space-y-1 overflow-auto font-mono text-xs text-[var(--color-ink-soft)]">
            {feed.length === 0 ? (
              <p>Run a pipeline to see live events stream in…</p>
            ) : (
              feed.map((ev) => (
                <div
                  key={ev.event_id}
                  className="animate-[var(--animate-fade-in)] border-b border-[var(--color-line)]/60 py-0.5"
                >
                  <span className="text-[var(--color-coral-600)]">{ev.type}</span>
                  {ev.step_name ? (
                    <span className="text-[var(--color-ink-soft)]"> · {ev.step_name}</span>
                  ) : null}
                </div>
              ))
            )}
          </div>
        </Card>
      </section>

      <section className="col-span-12 lg:col-span-3">
        <div className="h-[560px]">
          <ChatPanel run={run} events={events} />
        </div>
      </section>
    </div>
  );
}
