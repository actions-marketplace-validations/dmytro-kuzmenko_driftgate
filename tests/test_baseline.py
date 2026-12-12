"""Snapshot persistence, comparisons and gate boundaries."""

from pathlib import Path

import pytest

from driftgate.baseline import diff, load_baseline, save_baseline
from driftgate.models import BaselineDiff, BaselineSnapshot, GateThresholds, RunResult


def test_snapshot_round_trip(sample_run: RunResult, tmp_path: Path) -> None:
    path = tmp_path / "baseline.json"
    save_baseline(sample_run, path)
    assert "private" not in path.read_text(encoding="utf-8")
    snapshot = load_baseline(path)
    assert snapshot == BaselineSnapshot.from_run(sample_run)
    result = diff(snapshot, sample_run, GateThresholds())
    assert result.passed and not result.violations
    assert result == diff(snapshot, snapshot, GateThresholds())


def test_case_statuses(sample_run: RunResult) -> None:
    before = BaselineSnapshot.from_run(sample_run)
    after = before.model_copy(deep=True)
    before.case_scores = {"drop": 1, "gain": 0.6, "gone": 1, "same": 0.9, "fail": 0.8, "fix": 0.7}
    after.case_scores = {
        "drop": 0.9,
        "gain": 0.7,
        "new": 1,
        "same": 0.9 + 1e-12,
        "fail": 0.9,
        "fix": 0.7,
    }
    before.case_passed = {key: key != "fix" for key in before.case_scores}
    after.case_passed = {key: key != "fail" for key in after.case_scores}
    result = diff(before, after, GateThresholds())
    deltas = {d.case_id: d for d in result.case_deltas}
    assert list(deltas) == sorted(deltas)
    assert {key: d.status for key, d in deltas.items()} == {
        "drop": "regressed",
        "gain": "improved",
        "gone": "removed",
        "same": "unchanged",
        "new": "new",
        "fail": "regressed",
        "fix": "improved",
    }
    assert deltas["new"].baseline_score is deltas["new"].baseline_passed is None
    assert deltas["gone"].current_score is deltas["gone"].current_passed is None


def test_guardrail_regressions_and_fixes(sample_run: RunResult) -> None:
    before = BaselineSnapshot.from_run(sample_run)
    after = before.model_copy(deep=True)
    before.guardrails = {"broken": False, "fixed": False, "leak": True, "removed": True}
    after.guardrails = {"broken": False, "fixed": True, "leak": False, "new": False}
    result = diff(before, after, GateThresholds())
    assert result.guardrail_regressions == ["leak"]
    assert result.guardrail_fixes == ["fixed"]
    assert not result.passed and len(result.violations) == 1
    allowed = diff(before, after, GateThresholds(allow_guardrail_regressions=True))
    assert allowed.passed and allowed.guardrail_regressions == ["leak"]


def test_all_violations_reported(sample_run: RunResult) -> None:
    before = BaselineSnapshot.from_run(sample_run)
    sample_run.cases[0].passed = sample_run.guardrails[0].passed = False
    sample_run.cases[0].score = 0.5
    sample_run.cost.cost_per_1k_calls_usd *= 1.2
    sample_run.cost.latency_p50_ms = 80
    sample_run.cost.latency_p95_ms = 130
    result = diff(before, sample_run, GateThresholds())
    assert not result.passed
    assert len(result.violations) == 5
    assert result.pass_rate_delta == -1 and result.mean_score_delta == -0.5
    assert result.cost_delta_pct == pytest.approx(20)
    assert result.cost_per_1k_delta_usd == pytest.approx(0.2)
    assert result.p50_latency_delta_pct == pytest.approx(-20)
    assert result.p95_latency_delta_pct == pytest.approx(30)
    for label in ["pass rate", "mean score", "guardrail", "cost", "p95 latency"]:
        assert any(label in reason.lower() for reason in result.violations)


def test_threshold_equality_and_cost_per_call(sample_run: RunResult) -> None:
    before = BaselineSnapshot.from_run(sample_run)
    after = before.model_copy(deep=True)
    after.pass_rate -= 0.1
    after.mean_score -= 0.02
    after.cost.cost_per_1k_calls_usd *= 1.1
    after.cost.total_cost_usd *= 2.2
    after.cost.calls *= 2
    after.cost.latency_p95_ms *= 1.25
    assert diff(before, after, GateThresholds(max_pass_rate_drop=0.1)).passed


def test_zero_baseline(sample_run: RunResult) -> None:
    before = BaselineSnapshot.from_run(sample_run)
    before.cost.cost_per_1k_calls_usd = before.cost.latency_p50_ms = before.cost.latency_p95_ms = 0
    assert diff(before, before, GateThresholds()).passed
    result = diff(before, sample_run, GateThresholds())
    assert (
        result.cost_delta_pct == result.p50_latency_delta_pct == result.p95_latency_delta_pct == 0
    )
    assert len(result.violations) == 2 and not result.passed
    assert BaselineDiff.model_validate_json(result.model_dump_json()) == result
