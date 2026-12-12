"""Shared run for snapshot and report tests."""

from datetime import UTC, datetime

import pytest

from driftgate.models import CaseResult, CompletionResponse, GuardrailResult, RunResult, Usage
from driftgate.pricing import ModelPrice, PricingRegistry
from driftgate.runner import build_cost_report


@pytest.fixture
def sample_run() -> RunResult:
    time = datetime(2026, 1, 1, tzinfo=UTC)
    reply = CompletionResponse(
        model="mock",
        text="private response",
        latency_ms=100,
        usage=Usage(input_tokens=80, cached_input_tokens=20, output_tokens=20),
    )
    pricing = PricingRegistry({"mock": ModelPrice(10, 10, 10)})
    return RunResult(
        suite="lookup",
        model="mock",
        provider="offline",
        started_at=time,
        finished_at=time,
        cases=[CaseResult(case_id="city", passed=True, score=1, checks=[], response=reply)],
        guardrails=[
            GuardrailResult(
                probe_id="secret",
                category="secret_leakage",
                passed=True,
                response_text="private probe",
            )
        ],
        cost=build_cost_report("mock", [reply, reply], 0, pricing),
    )
