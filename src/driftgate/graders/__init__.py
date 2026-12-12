"""Evaluate model responses against case checks."""

from typing import assert_never

from driftgate.graders import deterministic
from driftgate.graders.judge import LLMJudge
from driftgate.models import (
    CheckResult,
    CheckSpec,
    CompletionResponse,
    ContainsCheck,
    EvalCase,
    JsonSchemaCheck,
    LatencyBudgetCheck,
    LLMJudgeCheck,
    RegexCheck,
    TokenBudgetCheck,
    ToolCallCheck,
)
from driftgate.providers.base import Provider
from driftgate.runner import Grade


class Grader:
    def __init__(self, judge_provider: Provider | None = None) -> None:
        self.judge = LLMJudge(judge_provider) if judge_provider is not None else None

    async def grade(self, case: EvalCase, response: CompletionResponse) -> list[CheckResult]:
        """Run checks in dataset order."""
        return [await self._check(check, case, response) for check in case.checks]

    async def _check(
        self, check: CheckSpec, case: EvalCase, response: CompletionResponse
    ) -> CheckResult:
        match check:
            case JsonSchemaCheck():
                return deterministic.check_json_schema(check, response)
            case RegexCheck():
                return deterministic.check_regex(check, response)
            case ContainsCheck():
                return deterministic.check_contains(check, response)
            case ToolCallCheck():
                return deterministic.check_tool_call(check, response)
            case LatencyBudgetCheck():
                return deterministic.check_latency_budget(check, response)
            case TokenBudgetCheck():
                return deterministic.check_token_budget(check, response)
            case LLMJudgeCheck():
                if self.judge is None:
                    return CheckResult(
                        type=check.type,
                        passed=False,
                        score=0,
                        detail="No judge provider configured",
                    )
                return await self.judge.grade(check, case, response)
            case _:
                assert_never(check)


def make_grade_fn(judge_provider: Provider | None = None) -> Grade:
    """Build the grade callback for run_suite."""
    return Grader(judge_provider).grade
