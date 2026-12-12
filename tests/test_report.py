"""PR comments and JSON output."""

from driftgate.baseline import diff
from driftgate.models import BaselineDiff, BaselineSnapshot, GateThresholds, RunResult
from driftgate.report import run_summary_markdown, to_json, to_markdown


def test_failure_report(sample_run: RunResult) -> None:
    sample_run.cases[0].case_id = "city|name\nlookup"
    baseline = BaselineSnapshot.from_run(sample_run)
    sample_run.cases[0].passed = sample_run.guardrails[0].passed = False
    sample_run.cases[0].score = 0.6
    sample_run.cost.output_tokens += 20
    sample_run.cost.cost_per_1k_calls_usd *= 1.5
    sample_run.cost.latency_p95_ms *= 2
    result = diff(baseline, sample_run, GateThresholds())
    restored = BaselineDiff.model_validate_json(to_json(result))
    assert restored == result
    markdown = to_markdown(restored)
    assert markdown.startswith("**FAIL**")
    assert "| Metric | Baseline | Current | Delta |" in markdown
    assert "| Pass rate | 100.00% | 0.00% | -100.00 pp |" in markdown
    assert "| Mean score | 1.0000 | 0.6000 | -0.4000 |" in markdown
    assert "| Guardrail pass rate | 100.00% | 0.00% | -100.00 pp |" in markdown
    assert "| Cost per 1k calls | $1.000000 | $1.500000 | +50.00% |" in markdown
    assert "| p50 latency | 100.00 ms | 100.00 ms | +0.00% |" in markdown
    assert "| p95 latency | 100.00 ms | 200.00 ms | +100.00% |" in markdown
    assert "| Tokens | 200 | 220 | +20 |" in markdown
    assert "### Regressed cases" in markdown
    assert r"| city\|name lookup | 1.0000 (pass) | 0.6000 (fail) |" in markdown
    assert "### Guardrail regressions\n\n- secret" in markdown
    assert "### Threshold violations" in markdown
    assert all(reason in markdown for reason in result.violations)
    assert "private" not in markdown and "private" not in to_json(result)


def test_passing_report(sample_run: RunResult) -> None:
    baseline = BaselineSnapshot.from_run(sample_run)
    result = diff(baseline, sample_run, GateThresholds())
    markdown = to_markdown(result, sample_run)
    assert markdown.startswith("**PASS**")
    assert "### Regressed cases\n\nNone." in markdown
    assert "### Threshold violations\n\nNone." in markdown


def test_zero_cost_report(sample_run: RunResult) -> None:
    baseline = BaselineSnapshot.from_run(sample_run)
    baseline.cost.cost_per_1k_calls_usd = 0
    markdown = to_markdown(diff(baseline, sample_run, GateThresholds()))
    assert "| Cost per 1k calls | $0.000000 | $1.000000 | N/A |" in markdown


def test_single_run(sample_run: RunResult) -> None:
    markdown = run_summary_markdown(sample_run)
    assert "lookup" in markdown and "mock" in markdown
    assert "1/1 cases passed. 1/1 probes passed." in markdown
    assert "| Tokens | 200 |" in markdown
    assert "Baseline" not in markdown and "private" not in markdown


def test_older_diff_can_use_current_run(sample_run: RunResult) -> None:
    result = diff(BaselineSnapshot.from_run(sample_run), sample_run, GateThresholds())
    legacy = BaselineDiff.model_validate_json(
        result.model_dump_json(exclude={"baseline_metrics", "current_metrics"})
    )
    assert "| Tokens | N/A | 200 | N/A |" in to_markdown(legacy, sample_run)
