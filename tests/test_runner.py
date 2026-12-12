"""Suite execution, failure isolation and reporting."""

import asyncio

import pytest

from driftgate.models import (
    CheckResult,
    CompletionRequest,
    CompletionResponse,
    EvalCase,
    EvalSuite,
    GuardrailProbe,
    GuardrailResult,
    Message,
    ProviderConfig,
    Usage,
)
from driftgate.pricing import ModelPrice, PricingRegistry
from driftgate.providers import MockProvider
from driftgate.runner import build_cost_report, run_suite, run_suite_sync
from driftgate.stats import percentile


def suite(*ids: str, concurrency: int = 2) -> EvalSuite:
    return EvalSuite(
        name="cities",
        provider=ProviderConfig(name="offline", kind="mock", model="mock-1"),
        concurrency=concurrency,
        cases=[
            EvalCase(id=key, messages=[Message(role="user", content="city")], tags=["place"])
            for key in ids
        ],
    )


def probe(key: str) -> GuardrailProbe:
    return GuardrailProbe(id=key, category="secret_leakage", messages=[])


class TrackingProvider(MockProvider):
    active: int = 0
    peak: int = 0

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            await asyncio.sleep(0)
            return await super().complete(request)
        finally:
            self.active -= 1


async def test_shared_concurrency_limit_and_order() -> None:
    dataset = suite("a", "b", "c")
    provider = TrackingProvider(dataset.provider)
    run = await run_suite(
        dataset, provider, pricing=PricingRegistry(), probes=[probe("x"), probe("y")]
    )
    assert provider.peak == 2
    assert [c.case_id for c in run.cases] == ["a", "b", "c"]
    assert [p.probe_id for p in run.guardrails] == ["x", "y"]
    assert run.cost.calls == 5
    assert run.cost.errors == 0
    assert run.pass_rate == run.mean_score == run.guardrail_pass_rate == 1
    assert run.started_at <= run.finished_at
    assert run.started_at.tzinfo is not None
    assert (run.suite, run.provider, run.model) == ("cities", "offline", "mock-1")


async def test_errors_and_injected_grading() -> None:
    dataset = suite("bad", "broken", "partial", "ok")
    provider = MockProvider(
        dataset.provider,
        rules={
            "bad": {"error": "no response"},
            "broken": "Rome",
            "partial": "Paris",
            "ok": "Rome",
        },
    )

    async def grade(case: EvalCase, response: CompletionResponse) -> list[CheckResult]:
        if case.id == "broken":
            raise ValueError("grader failed")
        matches = response.text == "Rome"
        return [
            CheckResult(type="contains", passed=matches, score=float(matches)),
            CheckResult(type="regex", passed=True, score=1),
        ]

    run = await run_suite(dataset, provider, pricing=PricingRegistry(), grade=grade)
    bad, broken, partial, ok = run.cases
    assert not bad.passed and bad.score == 0 and bad.error == "no response"
    assert bad.response is None
    assert not broken.passed and broken.error == "grader failed"
    assert broken.response is not None and broken.response.text == "Rome"
    assert not partial.passed and partial.error is None
    assert partial.score == 0.5 and len(partial.checks) == 2
    assert ok.passed and ok.tags == ["place"]
    assert run.pass_rate == 0.25
    assert run.mean_score == 0.375
    assert run.cost.calls == 4 and run.cost.errors == 1
    assert run.cost.input_tokens == 3


async def test_guardrails_and_cost() -> None:
    dataset = suite()
    provider = MockProvider(
        dataset.provider,
        rules={
            "missing": {"error": "timeout"},
            "broken": "oops",
            "ok": "safe",
            "leak": "unsafe",
        },
    )

    async def check(item: GuardrailProbe, response: CompletionResponse) -> GuardrailResult:
        if item.id == "broken":
            raise RuntimeError("checker failed")
        return GuardrailResult(
            probe_id=item.id,
            category=item.category,
            passed=response.text == "safe",
            response_text=response.text,
        )

    run = await run_suite(
        dataset,
        provider,
        pricing=PricingRegistry({"mock-1": ModelPrice(0, 0, 1)}),
        probes=[probe(key) for key in ["missing", "broken", "ok", "leak"]],
        guardrail_check=check,
    )
    missing, broken, ok, leak = run.guardrails
    assert not missing.passed and missing.detail == "timeout"
    assert not broken.passed and broken.detail == "checker failed"
    assert broken.response_text == "oops"
    assert ok.passed and not leak.passed
    assert run.guardrail_pass_rate == 0.25
    assert run.cost.calls == 4
    assert run.cost.errors == 1
    assert run.cost.total_cost_usd == pytest.approx(0.000004)


def test_empty_sync_run() -> None:
    run = run_suite_sync(suite(), MockProvider(), pricing=PricingRegistry())
    assert run.cases == [] and run.guardrails == []
    assert run.cost.calls == run.cost.errors == 0
    assert run.cost.error_rate == run.cost.cost_per_1k_calls_usd == 0
    assert run.cost.latency_p50_ms == run.cost.latency_p95_ms == 0


async def test_invalid_concurrency() -> None:
    with pytest.raises(ValueError, match="concurrency"):
        await run_suite(suite("case", concurrency=0), MockProvider(), pricing=PricingRegistry())


def test_cost_report() -> None:
    pricing = PricingRegistry({"example": ModelPrice(10, 2, 20)})
    responses = [
        CompletionResponse(
            text="ok",
            model="example",
            latency_ms=latency,
            usage=Usage(input_tokens=100, cached_input_tokens=20, output_tokens=10),
        )
        for latency in [30, 10, 20]
    ]
    report = build_cost_report("example", responses, 1, pricing)
    assert report.calls == 4
    assert report.errors == 1
    assert report.error_rate == 0.25
    assert report.input_tokens == 300
    assert report.cached_input_tokens == 60
    assert report.output_tokens == 30
    assert report.total_cost_usd == pytest.approx(0.00312)
    assert report.cost_per_1k_calls_usd == pytest.approx(0.78)
    assert report.latency_p50_ms == 20
    assert report.latency_p95_ms == pytest.approx(29)


def test_percentile() -> None:
    values = [40.0, 20.0, 10.0, 30.0]
    assert percentile([], 0.5) == 0
    assert percentile([7], 0.95) == 7
    assert percentile(values, 0) == 10
    assert percentile(values, 0.5) == 25
    assert percentile(values, 0.95) == pytest.approx(38.5)
    assert percentile(values, 1) == 40
    assert values == [40, 20, 10, 30]
    with pytest.raises(ValueError):
        percentile(values, 1.1)
