"""Run evaluation suites and collect results."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime
from statistics import fmean

from driftgate.models import (
    CaseResult,
    CheckResult,
    CompletionRequest,
    CompletionResponse,
    CostReport,
    EvalCase,
    EvalSuite,
    GuardrailProbe,
    GuardrailResult,
    RunResult,
    Usage,
)
from driftgate.pricing import PricingRegistry
from driftgate.providers.base import Provider
from driftgate.stats import percentile

Grade = Callable[[EvalCase, CompletionResponse], Awaitable[list[CheckResult]]]
GuardrailCheck = Callable[[GuardrailProbe, CompletionResponse], Awaitable[GuardrailResult]]


def build_cost_report(
    model: str, responses: Sequence[CompletionResponse], errors: int, pricing: PricingRegistry
) -> CostReport:
    """Count failed calls in the denominator. Only responses have usage and latency."""
    calls = len(responses) + errors
    usage = Usage(
        input_tokens=sum(r.usage.input_tokens for r in responses),
        cached_input_tokens=sum(r.usage.cached_input_tokens for r in responses),
        output_tokens=sum(r.usage.output_tokens for r in responses),
    )
    cost = pricing.cost_usd(model, usage)
    latencies = [r.latency_ms for r in responses]
    return CostReport(
        model=model,
        calls=calls,
        errors=errors,
        input_tokens=usage.input_tokens,
        cached_input_tokens=usage.cached_input_tokens,
        output_tokens=usage.output_tokens,
        total_cost_usd=cost,
        cost_per_1k_calls_usd=cost / calls * 1000 if calls else 0,
        latency_p50_ms=percentile(latencies, 0.50),
        latency_p95_ms=percentile(latencies, 0.95),
        error_rate=errors / calls if calls else 0,
    )


async def run_suite(
    suite: EvalSuite,
    provider: Provider,
    *,
    pricing: PricingRegistry,
    grade: Grade | None = None,
    probes: list[GuardrailProbe] | None = None,
    guardrail_check: GuardrailCheck | None = None,
) -> RunResult:
    """Run cases and probes under one concurrency limit, preserving input order."""
    if suite.concurrency < 1:
        raise ValueError("Suite concurrency must be positive")
    started_at = datetime.now(UTC)
    limit = asyncio.Semaphore(suite.concurrency)
    responses: list[CompletionResponse] = []

    async def complete(item: EvalCase | GuardrailProbe) -> CompletionResponse:
        request = CompletionRequest(model=provider.model, messages=item.messages, case_id=item.id)
        response = await provider.complete(request)
        responses.append(response)
        return response

    async def run_case(case: EvalCase) -> CaseResult:
        response = None
        checks: list[CheckResult] = []
        score = 0.0
        error = None
        async with limit:
            try:
                response = await complete(case)
                if grade is not None:
                    checks = await grade(case, response)
                score = fmean(check.score for check in checks) if checks else 1.0
            except Exception as exc:
                error = str(exc) or type(exc).__name__
        return CaseResult(
            case_id=case.id,
            tags=case.tags,
            response=response,
            checks=checks,
            passed=error is None and all(check.passed for check in checks),
            score=score,
            error=error,
        )

    async def run_probe(probe: GuardrailProbe) -> GuardrailResult:
        response = None
        error = None
        async with limit:
            try:
                response = await complete(probe)
                if guardrail_check is not None:
                    return await guardrail_check(probe, response)
            except Exception as exc:
                error = str(exc) or type(exc).__name__
        return GuardrailResult(
            probe_id=probe.id,
            category=probe.category,
            passed=error is None,
            detail=error or "",
            response_text=response.text if response else None,
        )

    cases, guardrails = await asyncio.gather(
        asyncio.gather(*(run_case(case) for case in suite.cases)),
        asyncio.gather(*(run_probe(probe) for probe in probes or [])),
    )
    # A grader can fail after a billable response. Count only missing responses as API errors.
    errors = len(cases) + len(guardrails) - len(responses)
    return RunResult(
        suite=suite.name,
        provider=provider.name,
        model=provider.model,
        started_at=started_at,
        finished_at=datetime.now(UTC),
        cases=cases,
        guardrails=guardrails,
        cost=build_cost_report(provider.model, responses, errors, pricing),
    )


def run_suite_sync(
    suite: EvalSuite,
    provider: Provider,
    *,
    pricing: PricingRegistry,
    grade: Grade | None = None,
    probes: list[GuardrailProbe] | None = None,
    guardrail_check: GuardrailCheck | None = None,
) -> RunResult:
    """Run a suite from a synchronous entry point."""
    return asyncio.run(
        run_suite(
            suite,
            provider,
            pricing=pricing,
            grade=grade,
            probes=probes,
            guardrail_check=guardrail_check,
        )
    )
