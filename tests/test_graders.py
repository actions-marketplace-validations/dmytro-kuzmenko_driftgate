"""Deterministic checks and runner integration."""

import pytest

from driftgate.graders import Grader, make_grade_fn
from driftgate.graders.deterministic import check_json_schema
from driftgate.models import (
    CheckSpec,
    CompletionResponse,
    ContainsCheck,
    EvalCase,
    EvalSuite,
    JsonSchemaCheck,
    LatencyBudgetCheck,
    LLMJudgeCheck,
    ProviderConfig,
    RegexCheck,
    TokenBudgetCheck,
    ToolCall,
    ToolCallCheck,
    Usage,
)
from driftgate.pricing import PricingRegistry
from driftgate.providers import MockProvider
from driftgate.runner import run_suite


@pytest.fixture
def response() -> CompletionResponse:
    return CompletionResponse(
        model="mock",
        text='{"city": "Rome", "id": 42}',
        latency_ms=20,
        usage=Usage(input_tokens=8, cached_input_tokens=5, output_tokens=2),
        tool_calls=[
            ToolCall(name="lookup", arguments={"id": 1}),
            ToolCall(
                name="lookup",
                arguments={
                    "id": 42,
                    "filters": {"cities": [{"name": "Rome", "country": "IT"}], "limit": 1},
                },
            ),
        ],
    )


@pytest.mark.parametrize(
    ("check", "passed"),
    [
        (JsonSchemaCheck(schema={"required": ["city"]}), True),
        (JsonSchemaCheck(schema={"properties": {"city": {"type": "number"}}}), False),
        (JsonSchemaCheck(schema={"type": "invalid"}), False),
        (RegexCheck(pattern=r'"id": \d+'), True),
        (RegexCheck(pattern=r"Paris"), False),
        (RegexCheck(pattern="Paris", must_match=False), True),
        (RegexCheck(pattern="Rome", must_match=False), False),
        (RegexCheck(pattern="(", must_match=False), False),
        (ContainsCheck(value="ROME"), True),
        (ContainsCheck(value="ROME", case_sensitive=True), False),
        (ContainsCheck(value="rome", must_contain=False), False),
        (ContainsCheck(value="rome", must_contain=False, case_sensitive=True), True),
        (
            ToolCallCheck(
                name="lookup", arguments_subset={"filters": {"cities": [{"name": "Rome"}]}}
            ),
            True,
        ),
        (ToolCallCheck(name="lookup", arguments_subset={"filters": {"limit": 2}}), False),
        (ToolCallCheck(name="lookup", arguments_subset={"filters": {"absent": None}}), False),
        (ToolCallCheck(name="lookup", arguments_subset={"id": True}), False),
        (ToolCallCheck(name="search"), False),
        (LatencyBudgetCheck(max_ms=20), True),
        (LatencyBudgetCheck(max_ms=19), False),
        (TokenBudgetCheck(max_output_tokens=2, max_total_tokens=10), True),
        (TokenBudgetCheck(max_output_tokens=1, max_total_tokens=10), False),
        (TokenBudgetCheck(max_output_tokens=2, max_total_tokens=9), False),
        (TokenBudgetCheck(max_output_tokens=0), False),
    ],
)
async def test_dispatch(check: CheckSpec, passed: bool, response: CompletionResponse) -> None:
    case = EvalCase(id="lookup", messages=[], checks=[check])
    (result,) = await Grader().grade(case, response)
    assert result.type == check.type
    assert result.passed is passed
    assert result.score == float(passed)
    if not passed:
        assert result.detail


def test_fenced_json_and_local_ref(response: CompletionResponse) -> None:
    response.text = f"  ```json\n{response.text}\n```\n"
    check = JsonSchemaCheck(
        schema={
            "$defs": {"city": {"type": "string"}},
            "properties": {"city": {"$ref": "#/$defs/city"}},
        }
    )
    assert check_json_schema(check, response).passed


@pytest.mark.parametrize("text", ["bad JSON", "NaN", "```json\n{\n```"])
def test_invalid_json(response: CompletionResponse, text: str) -> None:
    response.text = text
    result = check_json_schema(JsonSchemaCheck(schema={}), response)
    assert not result.passed and "Invalid JSON" in result.detail


def test_unresolved_reference(response: CompletionResponse) -> None:
    result = check_json_schema(JsonSchemaCheck(schema={"$ref": "urn:missing"}), response)
    assert not result.passed and "reference" in result.detail


async def test_missing_judge_preserves_other_checks() -> None:
    suite = EvalSuite(
        name="cities",
        provider=ProviderConfig(name="offline", kind="mock", model="mock"),
        cases=[
            EvalCase(
                id="lookup",
                messages=[],
                checks=[
                    ContainsCheck(value="Rome"),
                    LLMJudgeCheck(rubric="Correct capital"),
                    RegexCheck(pattern="Rome"),
                ],
            )
        ],
    )
    run = await run_suite(
        suite,
        MockProvider(rules={"lookup": "Rome"}),
        pricing=PricingRegistry(),
        grade=make_grade_fn(None),
    )
    (case,) = run.cases
    assert not case.passed and case.error is None
    assert case.score == pytest.approx(2 / 3)
    assert [c.type for c in case.checks] == ["contains", "llm_judge", "regex"]
    assert "No judge provider" in case.checks[1].detail
