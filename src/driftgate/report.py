"""Format evaluation results and baseline comparisons."""

from html import escape

from driftgate.models import BaselineDiff, RunMetrics, RunResult

_METRICS = (
    "Pass rate",
    "Mean score",
    "Guardrail pass rate",
    "Cost per 1k calls",
    "p50 latency",
    "p95 latency",
    "Tokens",
)


def _inline(text: str) -> str:
    """Keep identifiers and messages on one line and inside their table cells."""
    text = escape(" ".join(text.splitlines()), quote=False)
    for char in "\\|`*_[]~":
        text = text.replace(char, "\\" + char)
    return text


def _tokens(metrics: RunMetrics) -> int:
    return metrics.cost.input_tokens + metrics.cost.output_tokens


def _values(metrics: RunMetrics | None) -> list[str]:
    if metrics is None:
        return ["N/A"] * len(_METRICS)
    cost = metrics.cost
    return [
        f"{metrics.pass_rate:.2%}",
        f"{metrics.mean_score:.4f}",
        f"{metrics.guardrail_pass_rate:.2%}",
        f"${cost.cost_per_1k_calls_usd:.6f}",
        f"{cost.latency_p50_ms:.2f} ms",
        f"{cost.latency_p95_ms:.2f} ms",
        f"{_tokens(metrics):,}",
    ]


def _deltas(diff: BaselineDiff, current: RunMetrics | None) -> list[str]:
    baseline = diff.baseline_metrics
    guardrails = tokens = "N/A"
    cost = f"{diff.cost_delta_pct:+.2f}%"
    p50 = f"{diff.p50_latency_delta_pct:+.2f}%"
    p95 = f"{diff.p95_latency_delta_pct:+.2f}%"
    if baseline and current:
        change = current.guardrail_pass_rate - baseline.guardrail_pass_rate
        guardrails = f"{change * 100:+.2f} pp"
        tokens = f"{_tokens(current) - _tokens(baseline):+,}"
        old, new = baseline.cost, current.cost
        if not old.cost_per_1k_calls_usd and new.cost_per_1k_calls_usd:
            cost = "N/A"
        if not old.latency_p50_ms and new.latency_p50_ms:
            p50 = "N/A"
        if not old.latency_p95_ms and new.latency_p95_ms:
            p95 = "N/A"
    return [
        f"{diff.pass_rate_delta * 100:+.2f} pp",
        f"{diff.mean_score_delta:+.4f}",
        guardrails,
        cost,
        p50,
        p95,
        tokens,
    ]


def _case_value(score: float | None, passed: bool | None) -> str:
    if score is None or passed is None:
        return "N/A"
    return f"{score:.4f} ({'pass' if passed else 'fail'})"


def comparison_rows(
    diff: BaselineDiff, run: RunResult | None = None
) -> list[tuple[str, str, str, str]]:
    """Format the metric rows shared by the console and Markdown reports."""
    current = diff.current_metrics
    if current is None and run is not None:
        current = RunMetrics.from_result(run)
    return list(
        zip(
            _METRICS,
            _values(diff.baseline_metrics),
            _values(current),
            _deltas(diff, current),
            strict=True,
        )
    )


def to_markdown(diff: BaselineDiff, run: RunResult | None = None) -> str:
    """Render a PR comment. A run can supply current values for older diffs."""
    verdict = "PASS" if diff.passed else "FAIL"
    lines = [
        f"**{verdict}** — {_inline(diff.suite)} "
        f"({_inline(diff.baseline_model)} → {_inline(diff.current_model)})",
        "",
        "| Metric | Baseline | Current | Delta |",
        "| --- | ---: | ---: | ---: |",
    ]
    for label, old, new, change in comparison_rows(diff, run):
        lines.append(f"| {label} | {old} | {new} | {change} |")

    lines.extend(["", "### Regressed cases", ""])
    regressed = [case for case in diff.case_deltas if case.status == "regressed"]
    if regressed:
        lines.extend(["| Case | Baseline | Current |", "| --- | ---: | ---: |"])
        for case in regressed:
            before = _case_value(case.baseline_score, case.baseline_passed)
            after = _case_value(case.current_score, case.current_passed)
            lines.append(f"| {_inline(case.case_id)} | {before} | {after} |")
    else:
        lines.append("None.")

    for title, items in [
        ("Guardrail regressions", diff.guardrail_regressions),
        ("Threshold violations", diff.violations),
    ]:
        lines.extend(["", f"### {title}", ""])
        lines.extend([f"- {_inline(item)}" for item in items] or ["None."])
    return "\n".join(lines) + "\n"


def to_json(diff: BaselineDiff) -> str:
    return diff.model_dump_json(indent=2)


def run_summary_markdown(run: RunResult) -> str:
    """Summarize one run without applying baseline gates."""
    lines = [
        f"### {_inline(run.suite)} ({_inline(run.model)})",
        "",
        f"{sum(c.passed for c in run.cases)}/{len(run.cases)} cases passed. "
        f"{sum(g.passed for g in run.guardrails)}/{len(run.guardrails)} probes passed.",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
    ]
    for label, value in zip(_METRICS, _values(RunMetrics.from_result(run)), strict=True):
        lines.append(f"| {label} | {value} |")
    return "\n".join(lines) + "\n"
