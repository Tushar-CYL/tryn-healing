import type { RunEvent, RunState } from "./api";
import { Card } from "./ui";

// A plain-language explanation of HOW this run was handled: the pipeline
// structure, exactly where the issue occurred, and the mechanism (which tier
// diagnosed it, what fix was chosen, and the resolution path).
const TIER_EXPLAIN: Record<string, string> = {
  rule: "Rule fast-path — a known failure pattern matched, so it was fixed instantly with no LLM (free).",
  cache: "Knowledge-base cache — a similar past incident's fix was reused (free, instant).",
  llm_cheap: "Local model (phi3.5 via Ollama) reasoned about the failure.",
  llm_strong: "A stronger model was consulted after low confidence on the first pass.",
  fallback: "No tier could decide automatically, so it was escalated for human review.",
};

const FIX_EXPLAIN: Record<string, string> = {
  retry: "Retry the failed step as-is.",
  retry_with_backoff: "Wait (backoff) then retry — standard remedy for transient errors.",
  fix_parameter: "Correct an input parameter (e.g. reduce batch size / truncate input).",
  reroute: "Switch to a fallback provider / endpoint / model.",
  refresh_credential: "Refresh an expired or invalid credential.",
  skip_step: "Skip / quarantine the bad item and continue.",
  escalate: "No safe automatic fix — hand to a human.",
  none: "Not automatically recoverable.",
};

export function MechanismPanel({
  run,
  events,
}: {
  run: RunState | null;
  events: RunEvent[];
}) {
  if (!run) {
    return (
      <Card className="p-5 text-sm text-[var(--color-ink-soft)]">
        Select a run to see how it was handled.
      </Card>
    );
  }

  const diag = events.find((e) => e.type === "heal_diagnosed");
  const rolledBack = events.some((e) => e.type === "heal_rollback");
  const failedIdx = run.failed_step ? run.steps.indexOf(run.failed_step) : -1;

  const fix = diag ? String(diag.payload.fix_type) : null;
  const tier = diag ? String(diag.payload.tier) : null;
  const conf = diag ? Number(diag.payload.confidence) : null;
  const rootCause = diag ? String(diag.payload.root_cause ?? "") : "";

  return (
    <Card className="p-5">
      <div className="mb-4 text-xs font-semibold uppercase tracking-wider text-[var(--color-ink-soft)]">
        How this run was handled
      </div>

      <div className="space-y-4 text-sm">
        {/* 1. Structure */}
        <Section n={1} title="Pipeline structure">
          <p className="text-[var(--color-ink-soft)]">
            <span className="font-medium text-[var(--color-ink)]">{run.pipeline_name}</span>{" "}
            has {run.total_steps} steps:{" "}
            {run.steps.map((s, i) => (
              <span key={s}>
                <code className="rounded bg-[var(--color-surface-2)] px-1">{s}</code>
                {i < run.steps.length - 1 ? " → " : ""}
              </span>
            ))}
          </p>
        </Section>

        {/* 2. Where the issue is */}
        <Section n={2} title="Where the issue occurred">
          {run.failed_step ? (
            <p className="text-[var(--color-ink-soft)]">
              The failure was at{" "}
              {failedIdx >= 0 ? `step ${failedIdx + 1} of ${run.total_steps}` : "a step"} —{" "}
              <span className="font-medium text-red-500">{run.failed_step}</span>.
              <br />
              <code className="mt-1 inline-block rounded bg-red-50 px-1.5 py-0.5 text-xs text-red-700 dark:bg-red-950/50 dark:text-red-300">
                {run.last_error}
              </code>
            </p>
          ) : (
            <p className="text-[var(--color-ink-soft)]">No failure occurred in this run.</p>
          )}
        </Section>

        {/* 3. Mechanism used */}
        <Section n={3} title="Mechanism used to fix it">
          {diag ? (
            <div className="space-y-2 text-[var(--color-ink-soft)]">
              {rootCause ? (
                <p>
                  <span className="font-medium text-[var(--color-ink)]">Root cause:</span>{" "}
                  {rootCause}
                </p>
              ) : null}
              <div className="flex flex-wrap gap-1.5 font-mono text-xs">
                <Chip>tier = {tier}</Chip>
                <Chip>fix = {fix}</Chip>
                {conf != null ? <Chip>confidence = {conf}</Chip> : null}
              </div>
              <p>{tier ? TIER_EXPLAIN[tier] : ""}</p>
              <p>
                <span className="font-medium text-[var(--color-ink)]">Action:</span>{" "}
                {fix ? FIX_EXPLAIN[fix] : ""}
              </p>
            </div>
          ) : (
            <p className="text-[var(--color-ink-soft)]">
              No diagnosis was recorded for this run.
            </p>
          )}
        </Section>

        {/* 4. Resolution path */}
        <Section n={4} title="Resolution">
          <p className="text-[var(--color-ink-soft)]">
            {run.status === "completed"
              ? "The fix was applied, the run resumed from its last checkpoint, and it completed successfully — only the failed step was re-run, not the whole pipeline."
              : rolledBack
                ? "The applied fix did not resolve the failure, so it was automatically rolled back and escalated for human review."
                : run.status === "failed"
                  ? "No safe automatic fix was available, so the run was escalated for human review."
                  : `The run is currently ${run.status}.`}
          </p>
        </Section>
      </div>
    </Card>
  );
}

function Section({
  n,
  title,
  children,
}: {
  n: number;
  title: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex gap-3">
      <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-[var(--color-coral)]/15 text-xs font-semibold text-[var(--color-coral-600)]">
        {n}
      </span>
      <div className="min-w-0 flex-1">
        <div className="mb-1 font-medium text-[var(--color-ink)]">{title}</div>
        {children}
      </div>
    </div>
  );
}

function Chip({ children }: { children: React.ReactNode }) {
  return (
    <span className="rounded bg-[var(--color-surface-2)] px-1.5 py-0.5 text-[var(--color-ink-soft)]">
      {children}
    </span>
  );
}
