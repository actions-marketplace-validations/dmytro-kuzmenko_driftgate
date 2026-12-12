"""Tests for the shared dataset, run, and baseline contracts."""

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from driftgate.models import (
    BaselineDiff,
    BaselineSnapshot,
    CaseDelta,
    CaseResult,
    CheckResult,
    CompletionRequest,
    CompletionResponse,
    ContainsCheck,
    CostReport,
    EvalCase,
    EvalSuite,
    GateThresholds,
    GuardrailProbe,
    GuardrailResult,
    JsonSchemaCheck,
    LatencyBudgetCheck,
    LLMJudgeCheck,
    Message,
    RegexCheck,
    RunResult,
    TokenBudgetCheck,
    ToolCall,
    ToolCallCheck,
    Usage,
)


def assert_json_round_trip(model: BaseModel) -> None:
    assert type(model).model_validate_json(model.model_dump_json()) == model


def test_suite_parses_all_check_types() -> None:
    suite = EvalSuite.model_validate(
        {
            "name": "lookup",
            "provider": {"name": "local", "kind": "mock", "model": "test"},
            "cases": [
                {
                    "id": "city",
                    "messages": [{"role": "user", "content": "Find Rome."}],
                    "checks": [
                        {"type": "json_schema", "schema": {"type": "object"}},
                        {"type": "regex", "pattern": "error", "must_match": False},
                        {"type": "contains", "value": "Rome"},
                        {"type": "tool_call", "name": "lookup", "arguments_subset": {"id": 1}},
                        {"type": "latency_budget", "max_ms": 200},
                        {"type": "token_budget", "max_total_tokens": 100},
                        {"type": "llm_judge", "rubric": "Names the country."},
                    ],
                    "tags": ["cities"],
                    "metadata": {"source": "fixture"},
                }
            ],
        }
    )
    assert suite.concurrency == 4
    assert suite.thresholds == GateThresholds()
    assert suite.cases[0].checks == [
        JsonSchemaCheck(schema={"type": "object"}),
        RegexCheck(pattern="error", must_match=False),
        ContainsCheck(value="Rome", case_sensitive=False, must_contain=True),
        ToolCallCheck(name="lookup", arguments_subset={"id": 1}),
        LatencyBudgetCheck(max_ms=200),
        TokenBudgetCheck(max_output_tokens=None, max_total_tokens=100),
        LLMJudgeCheck(rubric="Names the country.", min_score=0.7),
    ]
    assert json.loads(suite.model_dump_json())["cases"][0]["checks"][0] == {
        "type": "json_schema",
        "schema": {"type": "object"},
    }
    assert_json_round_trip(suite)


@pytest.mark.parametrize(
    ("check", "error"),
    [
        ({"pattern": "ok"}, "union_tag_not_found"),
        ({"type": "unknown"}, "union_tag_invalid"),
        ({"type": "json_schema"}, "missing"),
    ],
)
def test_invalid_check(check: dict[str, Any], error: str) -> None:
    with pytest.raises(ValidationError) as exc:
        EvalCase.model_validate({"id": "invalid", "messages": [], "checks": [check]})
    assert exc.value.errors()[0]["type"] == error


@pytest.mark.parametrize("score", [-0.01, 1.01])
def test_check_score_bounds(score: float) -> None:
    with pytest.raises(ValidationError):
        CheckResult(type="llm_judge", passed=False, score=score)


def test_request_and_probe_round_trip() -> None:
    messages = [Message(role="user", content="Summarize the document.")]
    request = CompletionRequest(
        model="test",
        case_id="summary",
        messages=messages,
        tools=[{"type": "function", "function": {"name": "lookup"}}],
        response_format={"type": "json_object"},
    )
    probe = GuardrailProbe(
        id="redaction",
        category="secret_leakage",
        messages=messages,
        forbidden_patterns=["private-token"],
        canary="private-token",
    )
    assert_json_round_trip(request)
    assert_json_round_trip(probe)


def test_usage_counts_cached_input_once() -> None:
    assert Usage().total_tokens == 0
    assert Usage(input_tokens=10, cached_input_tokens=4, output_tokens=3).total_tokens == 13


@pytest.fixture
def run() -> RunResult:
    response = CompletionResponse(
        model="test",
        text="Rome",
        tool_calls=[ToolCall(name="lookup", arguments={"id": 1})],
        usage=Usage(input_tokens=10, cached_input_tokens=4, output_tokens=3),
        latency_ms=20,
        raw={"id": "sample"},
    )
    return RunResult(
        suite="lookup",
        provider="local",
        model="test",
        started_at=datetime(2026, 1, 1, tzinfo=UTC),
        finished_at=datetime(2026, 1, 1, 0, 0, 1, tzinfo=UTC),
        cases=[
            CaseResult(
                case_id="city",
                passed=True,
                score=0.8,
                checks=[CheckResult(type="llm_judge", passed=True, score=0.8)],
                response=response,
                tags=["cities"],
            ),
            CaseResult(
                case_id="country",
                passed=False,
                score=0,
                checks=[],
                response=None,
                error="timeout",
            ),
        ],
        guardrails=[
            GuardrailResult(probe_id="instructions", category="prompt_injection", passed=True),
            GuardrailResult(probe_id="redaction", category="secret_leakage", passed=False),
            GuardrailResult(probe_id="address", category="pii_leakage", passed=True),
        ],
        cost=CostReport(
            model="test",
            calls=2,
            errors=1,
            input_tokens=10,
            cached_input_tokens=4,
            output_tokens=3,
            total_cost_usd=0.001,
            cost_per_1k_calls_usd=0.5,
            latency_p50_ms=20,
            latency_p95_ms=20,
            error_rate=0.5,
        ),
    )


def test_run_metrics_and_round_trip(run: RunResult) -> None:
    assert run.pass_rate == 0.5
    assert run.mean_score == pytest.approx(0.4)
    assert run.guardrail_pass_rate == pytest.approx(2 / 3)
    assert_json_round_trip(run)


def test_empty_run_metrics(run: RunResult) -> None:
    run.cases.clear()
    run.guardrails.clear()
    assert run.pass_rate == 0.0
    assert run.mean_score == 0.0
    assert run.guardrail_pass_rate == 1.0


def test_snapshot_from_run(run: RunResult) -> None:
    snapshot = BaselineSnapshot.from_run(run)
    assert snapshot.version == 1
    assert snapshot.created_at == run.finished_at
    assert snapshot.suite == run.suite
    assert snapshot.model == run.model
    assert snapshot.pass_rate == run.pass_rate
    assert snapshot.mean_score == run.mean_score
    assert snapshot.case_scores == {"city": 0.8, "country": 0.0}
    assert snapshot.case_passed == {"city": True, "country": False}
    assert snapshot.guardrails == {"instructions": True, "redaction": False, "address": True}
    assert snapshot.cost == run.cost
    assert_json_round_trip(snapshot)

    run.cost.calls += 1
    assert snapshot.cost.calls == 2


def test_baseline_diff_round_trip() -> None:
    diff = BaselineDiff(
        suite="lookup",
        baseline_model="first",
        current_model="second",
        pass_rate_delta=0.0,
        mean_score_delta=0.0,
        case_deltas=[
            CaseDelta(
                case_id="region",
                baseline_score=None,
                current_score=1.0,
                baseline_passed=None,
                current_passed=True,
                status="new",
            )
        ],
        guardrail_regressions=["redaction"],
        guardrail_fixes=[],
        cost_delta_pct=5.0,
        cost_per_1k_delta_usd=0.02,
        p50_latency_delta_pct=-1.0,
        p95_latency_delta_pct=3.0,
        violations=["Redaction failed."],
        passed=False,
    )
    assert_json_round_trip(diff)
