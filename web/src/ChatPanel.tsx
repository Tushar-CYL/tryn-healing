import { useState } from "react";
import { Card } from "./ui";
import { api, type RunEvent, type RunState } from "./api";

interface Msg {
  role: "user" | "assistant";
  text: string;
}

// Failure kinds that are transient (safe to auto-retry).
const TRANSIENT = /(429|rate.?limit|timeout|timed out|temporar|connection|network|5\d\d|unavailable|throttl)/i;

// Chat side panel. Answers are grounded locally in the run's state + events
// (a streaming LLM endpoint can replace `answer()` later).
export function ChatPanel({
  run,
  events = [],
}: {
  run: RunState | null;
  events?: RunEvent[];
}) {
  const [messages, setMessages] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);

  const suggestions = [
    "Why did this run fail?",
    "What fix was applied?",
    "Is the failure transient?",
  ];

  function diagnosis(): RunEvent | undefined {
    return events.find((e) => e.type === "heal_diagnosed");
  }

  function answer(question: string): string {
    if (!run) return "Select a run to ask about an incident.";
    const q = question.toLowerCase();

    // NOTE: check "transient" BEFORE "fail" — the word "failure" contains
    // "fail" and would otherwise match the wrong branch.
    if (/transient|retry|temporary|recoverable/.test(q)) {
      const err = run.last_error ?? "";
      const diag = diagnosis();
      const isTransient = TRANSIENT.test(err) || diag?.payload.is_transient === true;
      if (run.heal_attempts === 0 && !run.failed_step) {
        return "This run had no failure, so there is nothing to classify.";
      }
      return isTransient
        ? `Yes — this is a transient failure (${run.last_error ?? "rate limit / timeout"}). ` +
            "The healer treats it as safe to retry, which is why it applied a backoff-and-retry fix automatically."
        : `No — this failure does not look transient (${run.last_error ?? "unknown"}), ` +
            "so it would need a targeted fix or human review rather than a blind retry.";
    }

    if (/what fix|fix|heal|applied|remediat/.test(q)) {
      const diag = diagnosis();
      if (diag) {
        return (
          `The diagnostician chose '${String(diag.payload.fix_type)}' ` +
          `(via the ${String(diag.payload.tier)} tier, confidence ${String(diag.payload.confidence)}). ` +
          `Run is now '${run.status}' after ${run.heal_attempts} heal attempt(s).`
        );
      }
      return run.heal_attempts > 0
        ? `The healer ran ${run.heal_attempts} attempt(s); the run is now '${run.status}'.`
        : "No fix was needed for this run.";
    }

    if (/why|fail|fault|wrong|error|cause/.test(q)) {
      return run.failed_step
        ? `Step '${run.failed_step}' failed: ${run.last_error ?? "unknown error"}.`
        : "This run did not record a failure.";
    }

    return `Run ${run.run_id} is '${run.status}' (${run.current_step_index}/${run.total_steps} steps, ${run.heal_attempts} heal attempt(s)).`;
  }

  async function send(text: string) {
    if (!text.trim() || busy) return;
    setMessages((m) => [...m, { role: "user", text }]);
    setInput("");

    if (!run) {
      setMessages((m) => [
        ...m,
        { role: "assistant", text: "Select a run to ask about an incident." },
      ]);
      return;
    }

    setBusy(true);
    try {
      // Ask the backend (real LLM if configured); fall back to local reasoning.
      const { answer: reply } = await api.chat(run.run_id, text);
      setMessages((m) => [...m, { role: "assistant", text: reply }]);
    } catch {
      setMessages((m) => [...m, { role: "assistant", text: answer(text) }]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="flex h-full flex-col">
      <div className="flex items-center gap-2 border-b border-[var(--color-line)] px-4 py-3 text-sm font-semibold text-[var(--color-ink)]">
        <span className="flex h-6 w-6 items-center justify-center rounded-lg bg-[var(--color-coral)]/15 text-[var(--color-coral-600)]">
          ✦
        </span>
        Assistant
      </div>

      <div className="flex-1 space-y-3 overflow-auto p-4">
        {messages.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center text-center">
            <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-[var(--color-coral)]/12 text-2xl text-[var(--color-coral-600)]">
              ✦
            </div>
            <p className="mt-3 text-sm font-medium text-[var(--color-ink)]">
              Ask anything about this incident
            </p>
            <p className="mt-1 text-xs text-[var(--color-ink-soft)]">
              Grounded in the selected run
            </p>
            <div className="mt-4 flex flex-wrap justify-center gap-2">
              {suggestions.map((s) => (
                <button
                  key={s}
                  onClick={() => send(s)}
                  className="rounded-full border border-[var(--color-line)] px-3 py-1 text-xs text-[var(--color-ink-soft)] transition-colors hover:border-[var(--color-coral)]/40 hover:bg-[var(--color-coral)]/8 hover:text-[var(--color-coral-600)]"
                >
                  {s}
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((m, i) => (
            <div
              key={i}
              className={`max-w-[85%] animate-[var(--animate-pop)] rounded-2xl px-3 py-2 text-sm ${
                m.role === "user"
                  ? "ml-auto bg-[var(--color-coral)] text-white"
                  : "bg-[var(--color-surface-2)] text-[var(--color-ink)]"
              }`}
            >
              {m.text}
            </div>
          ))
        )}
        {busy ? (
          <div className="flex max-w-[85%] gap-1 rounded-2xl bg-[var(--color-surface-2)] px-3 py-3">
            <span className="h-2 w-2 animate-bounce rounded-full bg-[var(--color-coral)] [animation-delay:-0.2s]" />
            <span className="h-2 w-2 animate-bounce rounded-full bg-[var(--color-coral)] [animation-delay:-0.1s]" />
            <span className="h-2 w-2 animate-bounce rounded-full bg-[var(--color-coral)]" />
          </div>
        ) : null}
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          send(input);
        }}
        className="flex gap-2 border-t border-[var(--color-line)] p-3"
      >
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ask about this run…"
          className="flex-1 rounded-xl border border-[var(--color-line)] bg-[var(--color-surface)] px-3 py-2 text-sm text-[var(--color-ink)] outline-none transition-colors focus:border-[var(--color-coral)]"
        />
        <button
          type="submit"
          className="rounded-xl bg-[var(--color-coral)] px-3 py-2 text-sm font-medium text-white transition-colors hover:bg-[var(--color-coral-600)]"
        >
          Send
        </button>
      </form>
    </Card>
  );
}
