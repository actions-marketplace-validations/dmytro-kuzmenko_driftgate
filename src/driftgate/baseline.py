"""Read, write, and compare baseline snapshots."""

from pathlib import Path

from driftgate.models import (
    BaselineDiff,
    BaselineSnapshot,
    CaseDelta,
    CaseStatus,
    GateThresholds,
    RunMetrics,
    RunResult,
)
from driftgate.stats import percent_change

_EPSILON = 1e-9


def save_baseline(run: RunResult, path: str | Path) -> None:
    """Save a readable snapshot without response text or prompts."""
    snapshot = BaselineSnapshot.from_run(run)
    Path(path).write_text(snapshot.model_dump_json(indent=2) + "\n", encoding="utf-8")


def load_baseline(path: str | Path) -> BaselineSnapshot:
    return BaselineSnapshot.model_validate_json(Path(path).read_bytes())


def _case_delta(key: str, before: BaselineSnapshot, after: BaselineSnapshot) -> CaseDelta:
    old, new = before.case_scores.get(key), after.case_scores.get(key)
    was_passing, passing = before.case_passed.get(key), after.case_passed.get(key)
    status: CaseStatus
    if old is None:
        status = "new"
    elif new is None:
        status = "removed"
    elif was_passing != passing:
        # A hard check can start failing even when a judge awards a higher score.
        status = "improved" if passing else "regressed"
    elif new < old - _EPSILON:
        status = "regressed"
    elif new > old + _EPSILON:
        status = "improved"
    else:
        status = "unchanged"
    return CaseDelta(
        case_id=key,
        baseline_score=old,
        current_score=new,
        baseline_passed=was_passing,
        current_passed=passing,
        status=status,
    )


def diff(
    baseline: BaselineSnapshot,
    current: RunResult | BaselineSnapshot,
    thresholds: GateThresholds,
) -> BaselineDiff:
    """Compare cases and shared probes by ID. Positive deltas mean the metric rose."""
    if isinstance(current, RunResult):
        current = BaselineSnapshot.from_run(current)

    case_ids = sorted(baseline.case_scores.keys() | current.case_scores.keys())
    shared = sorted(baseline.guardrails.keys() & current.guardrails.keys())
    regressions = [k for k in shared if baseline.guardrails[k] and not current.guardrails[k]]
    fixes = [k for k in shared if not baseline.guardrails[k] and current.guardrails[k]]

    pass_delta = current.pass_rate - baseline.pass_rate
    score_delta = current.mean_score - baseline.mean_score
    old, new = baseline.cost, current.cost
    old_cost, new_cost = old.cost_per_1k_calls_usd, new.cost_per_1k_calls_usd
    cost_pct = percent_change(old_cost, new_cost)
    p95_pct = percent_change(old.latency_p95_ms, new.latency_p95_ms)

    violations = []
    if -pass_delta > thresholds.max_pass_rate_drop + _EPSILON:
        violations.append(
            f"Pass rate dropped by {-pass_delta * 100:.2f} percentage points "
            f"(limit {thresholds.max_pass_rate_drop * 100:g})."
        )
    if -score_delta > thresholds.max_mean_score_drop + _EPSILON:
        violations.append(
            f"Mean score dropped by {-score_delta:.4f} (limit {thresholds.max_mean_score_drop:g})."
        )
    if regressions and not thresholds.allow_guardrail_regressions:
        noun = "regression" if len(regressions) == 1 else "regressions"
        violations.append(f"Found {len(regressions)} guardrail {noun} (limit 0).")
    for label, before, after, change, limit in [
        ("Cost per 1k calls (USD)", old_cost, new_cost, cost_pct, thresholds.max_cost_increase_pct),
        (
            "p95 latency (ms)",
            old.latency_p95_ms,
            new.latency_p95_ms,
            p95_pct,
            thresholds.max_p95_latency_increase_pct,
        ),
    ]:
        if before == 0 and after > 0:
            violations.append(
                f"{label} rose from zero to {after:g}. The allowed increase was zero."
            )
        elif change > limit + _EPSILON:
            violations.append(f"{label} increased by {change:.2f}% (limit {limit:g}%).")

    return BaselineDiff(
        suite=current.suite,
        baseline_model=baseline.model,
        current_model=current.model,
        pass_rate_delta=pass_delta,
        mean_score_delta=score_delta,
        case_deltas=[_case_delta(key, baseline, current) for key in case_ids],
        guardrail_regressions=regressions,
        guardrail_fixes=fixes,
        cost_delta_pct=cost_pct,
        cost_per_1k_delta_usd=new_cost - old_cost,
        p50_latency_delta_pct=percent_change(old.latency_p50_ms, new.latency_p50_ms),
        p95_latency_delta_pct=p95_pct,
        violations=violations,
        passed=not violations,
        baseline_metrics=RunMetrics.from_result(baseline),
        current_metrics=RunMetrics.from_result(current),
    )
