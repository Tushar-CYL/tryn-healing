"""Analytics — prove the value with hard numbers.

Computes the SLO-style metrics that justify enabling autonomous healing, derived
purely from the event log (so they are exact, not sampled):

* **heal success rate** — runs that recovered vs. runs that failed terminally.
* **MTTR** — mean time from first failure to resumption, per run and overall.
* **tier distribution** — how often each diagnosis tier answered (rule/cache/
  cheap/strong), the basis for the cost story (rule+cache are free).
* **false-heal rate** — fixes applied that were followed by another failure of
  the same step (a heal that didn't actually work).

These are the figures the P10 dashboard and any CI gate read.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from healer.models import Event, EventType


class HealMetrics(BaseModel):
    """Aggregated healing metrics over a set of runs."""

    total_runs: int = 0
    completed_runs: int = 0
    failed_runs: int = 0
    runs_with_heal: int = 0
    heal_attempts: int = 0
    heals_applied: int = 0
    escalations: int = 0
    false_heals: int = 0
    tier_counts: dict[str, int] = Field(default_factory=dict)
    mttr_seconds: float | None = None

    @property
    def heal_success_rate(self) -> float:
        """Fraction of runs that needed healing and recovered."""

        if self.runs_with_heal == 0:
            return 0.0
        recovered = self.runs_with_heal - self.failed_runs
        return max(0.0, recovered) / self.runs_with_heal

    @property
    def false_heal_rate(self) -> float:
        if self.heals_applied == 0:
            return 0.0
        return self.false_heals / self.heals_applied


def compute_metrics(runs_events: list[list[Event]]) -> HealMetrics:
    """Aggregate metrics across many runs' event histories."""

    metrics = HealMetrics()
    mttr_samples: list[float] = []

    for events in runs_events:
        if not events:
            continue
        metrics.total_runs += 1
        _accumulate_run(events, metrics, mttr_samples)

    if mttr_samples:
        metrics.mttr_seconds = sum(mttr_samples) / len(mttr_samples)
    return metrics


def _accumulate_run(
    events: list[Event], metrics: HealMetrics, mttr_samples: list[float]
) -> None:
    had_failure = False
    applied_after_fail_for_step: dict[str, int] = {}
    first_fail_time = None

    for ev in events:
        et = ev.type
        if et == EventType.STEP_FAILED:
            had_failure = True
            if first_fail_time is None:
                first_fail_time = ev.created_at
            step = ev.step_name or ""
            # A new failure after a fix was applied to this step = false heal.
            if applied_after_fail_for_step.get(step, 0) > 0:
                metrics.false_heals += 1
                applied_after_fail_for_step[step] = 0
        elif et == EventType.HEAL_REQUESTED:
            metrics.heal_attempts += 1
        elif et == EventType.HEAL_DIAGNOSED:
            tier = ev.payload.get("tier")
            if tier:
                metrics.tier_counts[tier] = metrics.tier_counts.get(tier, 0) + 1
            if ev.payload.get("approved") is False:
                metrics.escalations += 1
        elif et == EventType.HEAL_APPLIED:
            metrics.heals_applied += 1
            step = ev.step_name or ""
            applied_after_fail_for_step[step] = applied_after_fail_for_step.get(step, 0) + 1
        elif et == EventType.RUN_RESUMED and first_fail_time is not None:
            mttr_samples.append((ev.created_at - first_fail_time).total_seconds())
        elif et == EventType.RUN_COMPLETED:
            metrics.completed_runs += 1
        elif et == EventType.RUN_FAILED:
            metrics.failed_runs += 1

    if had_failure:
        metrics.runs_with_heal += 1
