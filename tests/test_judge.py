"""Judge prompts and response parsing through a deterministic provider."""

import pytest

from driftgate.graders import make_grade_fn
from driftgate.models import (
    CheckResult,
    CompletionRequest,
    CompletionResponse,
    EvalCase,
    LLMJudgeCheck,
    Message,
    Usage,
)
from driftgate.providers import MockProvider


async def grade(provider: MockProvider, minimum: float = 0.7) -> CheckResult:
    case = EvalCase(
        id="capital",
        messages=[Message(role="user", content="Capital of Italy?")],
        checks=[LLMJudgeCheck(rubric="Names the capital.", min_score=minimum)],
    )
    response = CompletionResponse(text="Rome", model="candidate", usage=Usage(), latency_ms=5)
    (result,) = await make_grade_fn(provider)(case, response)
    return result


async def test_rubric_and_threshold() -> None:
    class RecordingMock(MockProvider):
        request: CompletionRequest

        async def complete(self, request: CompletionRequest) -> CompletionResponse:
            self.request = request
            return await super().complete(request)

    provider = RecordingMock(rules={"capital": '{"score":0.7,"reason":"Correct city"}'})
    result = await grade(provider)
    assert result == CheckResult(type="llm_judge", passed=True, score=0.7, detail="Correct city")
    request = provider.request
    assert request.model == provider.model and request.temperature == 0
    assert "Names the capital." in request.messages[0].content
    assert "strict JSON" in request.messages[0].content
    assert "Capital of Italy?" in request.messages[1].content
    assert "Rome" in request.messages[1].content


@pytest.mark.parametrize(("score", "expected"), [(2, 1.0), (-1, 0.0), (0.65, 0.65)])
async def test_clamp_fenced_json(score: float, expected: float) -> None:
    text = f'```json\n{{"score": {score}, "reason": "graded"}}\n```'
    result = await grade(MockProvider(rules={"capital": text}))
    assert result.score == expected
    assert result.passed == (expected >= 0.7)


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "[]",
        '{"score":1}',
        '{"reason":"missing score"}',
        '{"score":true,"reason":"bad"}',
        '{"score":NaN,"reason":"bad"}',
        '{"score":1e999,"reason":"bad"}',
        '{"score":"great","reason":"bad"}',
    ],
)
async def test_invalid_verdict_always_fails(text: str) -> None:
    result = await grade(MockProvider(rules={"capital": text}), minimum=0)
    assert not result.passed and result.score == 0
    assert "Invalid judge JSON" in result.detail


async def test_judge_provider_error() -> None:
    result = await grade(MockProvider(rules={"capital": {"error": "unavailable"}}))
    assert not result.passed and result.score == 0
    assert "unavailable" in result.detail
