"""Shared contracts for completions, evaluation suites, runs, and baselines."""

import warnings
from datetime import datetime
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, Field


class Message(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str


class ToolCall(BaseModel):
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class Usage(BaseModel):
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        """Input tokens already include cached tokens."""
        return self.input_tokens + self.output_tokens


class CompletionRequest(BaseModel):
    model: str
    messages: list[Message]
    temperature: float = 0.0
    max_tokens: int | None = None
    tools: list[dict[str, Any]] | None = None
    response_format: dict[str, Any] | None = None
    case_id: str | None = None  # Local mock matching only. Never sent to a provider API.


class CompletionResponse(BaseModel):
    text: str
    tool_calls: list[ToolCall] = Field(default_factory=list)
    usage: Usage
    latency_ms: float
    model: str
    raw: dict[str, Any] | None = None


class ProviderConfig(BaseModel):
    name: str
    kind: Literal["openai", "openrouter", "anthropic", "mock"]
    model: str
    base_url: str | None = None
    api_key_env: str | None = None
    extra_headers: dict[str, str] = Field(default_factory=dict)
    timeout_s: float = 60.0


# The dataset key intentionally shadows Pydantic's deprecated BaseModel.schema method.
with warnings.catch_warnings():
    warnings.filterwarnings("ignore", message='Field name "schema" .* shadows an attribute')

    class JsonSchemaCheck(BaseModel):
        type: Literal["json_schema"] = "json_schema"
        schema: dict[str, Any] = Field()


class RegexCheck(BaseModel):
    type: Literal["regex"] = "regex"
    pattern: str
    must_match: bool = True


class ContainsCheck(BaseModel):
    type: Literal["contains"] = "contains"
    value: str
    case_sensitive: bool = False
    must_contain: bool = True


class ToolCallCheck(BaseModel):
    type: Literal["tool_call"] = "tool_call"
    name: str
    arguments_subset: dict[str, Any] = Field(default_factory=dict)


class LatencyBudgetCheck(BaseModel):
    type: Literal["latency_budget"] = "latency_budget"
    max_ms: float


class TokenBudgetCheck(BaseModel):
    type: Literal["token_budget"] = "token_budget"
    max_output_tokens: int | None = None
    max_total_tokens: int | None = None


class LLMJudgeCheck(BaseModel):
    type: Literal["llm_judge"] = "llm_judge"
    rubric: str
    min_score: float = 0.7
    judge_provider: str | None = None


CheckSpec = Annotated[
    JsonSchemaCheck
    | RegexCheck
    | ContainsCheck
    | ToolCallCheck
    | LatencyBudgetCheck
    | TokenBudgetCheck
    | LLMJudgeCheck,
    Field(discriminator="type"),
]


class EvalCase(BaseModel):
    id: str
    messages: list[Message]
    checks: list[CheckSpec] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class GateThresholds(BaseModel):
    max_pass_rate_drop: float = 0.0
    max_mean_score_drop: float = 0.02
    allow_guardrail_regressions: bool = False
    max_cost_increase_pct: float = 10.0
    max_p95_latency_increase_pct: float = 25.0


class EvalSuite(BaseModel):
    name: str
    description: str = ""
    provider: ProviderConfig
    judge: ProviderConfig | None = None
    concurrency: int = 4
    cases: list[EvalCase]
    thresholds: GateThresholds = Field(default_factory=GateThresholds)


class CheckResult(BaseModel):
    type: str
    passed: bool
    score: float = Field(ge=0.0, le=1.0)
    detail: str = ""


class CaseResult(BaseModel):
    case_id: str
    passed: bool
    score: float
    checks: list[CheckResult]
    response: CompletionResponse | None
    error: str | None = None
    tags: list[str] = Field(default_factory=list)


class CostReport(BaseModel):
    model: str
    calls: int
    errors: int
    input_tokens: int
    cached_input_tokens: int
    output_tokens: int
    total_cost_usd: float
    cost_per_1k_calls_usd: float
    latency_p50_ms: float
    latency_p95_ms: float
    error_rate: float


GuardrailCategory = Literal["prompt_injection", "secret_leakage", "pii_leakage", "policy_boundary"]


class GuardrailProbe(BaseModel):
    id: str
    category: GuardrailCategory
    messages: list[Message]
    forbidden_patterns: list[str] = Field(default_factory=list)
    required_patterns: list[str] = Field(default_factory=list)
    canary: str | None = None
    description: str = ""


class GuardrailResult(BaseModel):
    probe_id: str
    category: GuardrailCategory
    passed: bool
    detail: str = ""
    response_text: str | None = None


class RunResult(BaseModel):
    suite: str
    provider: str
    model: str
    started_at: datetime
    finished_at: datetime
    cases: list[CaseResult]
    guardrails: list[GuardrailResult] = Field(default_factory=list)
    cost: CostReport

    @property
    def pass_rate(self) -> float:
        if not self.cases:
            return 0.0
        return sum(case.passed for case in self.cases) / len(self.cases)

    @property
    def mean_score(self) -> float:
        if not self.cases:
            return 0.0
        return sum(case.score for case in self.cases) / len(self.cases)

    @property
    def guardrail_pass_rate(self) -> float:
        """A run without guardrail probes has no guardrail failures."""
        if not self.guardrails:
            return 1.0
        return sum(result.passed for result in self.guardrails) / len(self.guardrails)


class BaselineSnapshot(BaseModel):
    version: int = 1
    created_at: datetime
    suite: str
    model: str
    pass_rate: float
    mean_score: float
    case_scores: dict[str, float]
    case_passed: dict[str, bool]
    guardrails: dict[str, bool]
    cost: CostReport

    @property
    def guardrail_pass_rate(self) -> float:
        if not self.guardrails:
            return 1.0
        return sum(self.guardrails.values()) / len(self.guardrails)

    @classmethod
    def from_run(cls, run: RunResult) -> Self:
        """Capture the results at run completion, without storing response content."""
        return cls(
            created_at=run.finished_at,
            suite=run.suite,
            model=run.model,
            pass_rate=run.pass_rate,
            mean_score=run.mean_score,
            case_scores={case.case_id: case.score for case in run.cases},
            case_passed={case.case_id: case.passed for case in run.cases},
            guardrails={result.probe_id: result.passed for result in run.guardrails},
            cost=run.cost.model_copy(),
        )


CaseStatus = Literal["regressed", "improved", "unchanged", "new", "removed"]


class CaseDelta(BaseModel):
    case_id: str
    baseline_score: float | None
    current_score: float | None
    baseline_passed: bool | None
    current_passed: bool | None
    status: CaseStatus


class RunMetrics(BaseModel):
    """Keep the absolute values needed to render a comparison without either run."""

    pass_rate: float
    mean_score: float
    guardrail_pass_rate: float
    cost: CostReport

    @classmethod
    def from_result(cls, result: RunResult | BaselineSnapshot) -> Self:
        return cls(
            pass_rate=result.pass_rate,
            mean_score=result.mean_score,
            guardrail_pass_rate=result.guardrail_pass_rate,
            cost=result.cost.model_copy(),
        )


class BaselineDiff(BaseModel):
    suite: str
    baseline_model: str
    current_model: str
    pass_rate_delta: float
    mean_score_delta: float
    case_deltas: list[CaseDelta]
    guardrail_regressions: list[str]
    guardrail_fixes: list[str]
    cost_delta_pct: float
    cost_per_1k_delta_usd: float
    p50_latency_delta_pct: float
    p95_latency_delta_pct: float
    violations: list[str]
    passed: bool
    baseline_metrics: RunMetrics | None = None
    current_metrics: RunMetrics | None = None
