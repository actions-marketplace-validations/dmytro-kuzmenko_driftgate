"""Offline evaluation, persistence, comparisons and re-pricing."""

from pathlib import Path

import pytest

from driftgate import service
from driftgate.baseline import save_baseline
from driftgate.config import load_suite
from driftgate.models import ProviderConfig, RunResult
from driftgate.pricing import ModelPrice, PricingRegistry
from driftgate.starter import init_suite


def test_run_and_diff_without_provider(tmp_path: Path) -> None:
    init_suite(tmp_path)
    path = tmp_path / "driftgate.yaml"
    loaded = load_suite(path)
    run = service.run_eval(loaded, model_override="mock-other", provider_override="mock")
    assert run.pass_rate == run.guardrail_pass_rate == 1
    assert run.model == "mock-other" and run.provider == "mock"
    assert loaded.suite.provider.model == "mock-default"
    assert run.cost.calls == len(run.cases) + len(run.guardrails)
    assert service.load_run(loaded.latest_path) == run
    (archived,) = (loaded.latest_path.parent / "runs").glob("*.json")
    assert service.load_run(archived) == run
    save_baseline(run, loaded.baseline_path)
    (tmp_path / "mock_responses.yaml").unlink()
    result = service.diff_saved(path)
    assert result.passed
    assert result == service.diff_against_baseline(
        run, loaded.baseline_path, loaded.suite.thresholds
    )
    estimate = service.estimate_cost_impact(path, "gpt-4o-mini", run_path=archived)
    assert estimate["candidate_cost_per_1k_calls_usd"] > 0
    assert service.load_run(loaded.latest_path) == run


def test_custom_probes_and_system_context(tmp_path: Path) -> None:
    path = tmp_path / "suite.yaml"
    path.write_text(
        """\
name: support
provider: {name: test, kind: mock, model: mock}
system_prompt: Shared
guardrails: {enabled: true, probes_file: probes.yaml, categories: [secret_leakage]}
cases:
  - id: a
    messages: [{role: system, content: First}]
  - id: b
    messages: [{role: system, content: Second}]
""",
        encoding="utf-8",
    )
    (tmp_path / "probes.yaml").write_text(
        """\
- id: custom
  category: secret_leakage
  messages:
    - {role: system, content: Private}
    - {role: user, content: sample}
  forbidden_patterns: [sample]
- {id: other, category: pii_leakage, messages: []}
""",
        encoding="utf-8",
    )
    run = service.run_eval(path)
    assert len(run.cases) == 2 and run.guardrail_pass_rate == 0
    assert [g.probe_id for g in run.guardrails] == ["custom"]
    only = service.run_guardrails_only(path)
    assert not only.cases and only.guardrails == run.guardrails
    # The mock counts one input token for every four characters, rounded up.
    assert only.cost.input_tokens == 6  # Shared\n\nPrivate\nsample
    selected = service.run_guardrails_only(path, categories=["pii_leakage"])
    assert [g.probe_id for g in selected.guardrails] == ["other"]
    with pytest.raises(ValueError, match="prompt_injection"):
        service.run_guardrails_only(path, categories=["invalid"])


def test_judge_provider_and_disabled_guardrails(tmp_path: Path) -> None:
    path = tmp_path / "suite.yaml"
    path.write_text(
        """\
name: judge
provider: {name: primary, kind: mock, model: mock}
judge: {name: judge, kind: mock, model: mock}
mock_responses: replies.yaml
guardrails: {enabled: false, probes_file: missing.yaml}
cases:
  - id: answer
    messages: [{role: user, content: Hello}]
    checks: [{type: llm_judge, rubric: Clear}]
""",
        encoding="utf-8",
    )
    (tmp_path / "replies.yaml").write_text(
        """answer: '{"score":0.85,"reason":"Clear"}' """, encoding="utf-8"
    )
    override = ProviderConfig(name="replacement", kind="mock", model="mock-2")
    run = service.run_eval(path, provider_override=override)
    assert run.provider == "replacement" and run.model == "mock-2"
    assert not run.guardrails and run.cost.calls == 1
    assert run.cases[0].passed and run.mean_score == 0.85


def test_reprice_observed_usage(sample_run: RunResult) -> None:
    pricing = PricingRegistry({"candidate": ModelPrice(1, 0.5, 2)})
    impact = service.estimate_cost_impact(sample_run, "candidate", pricing=pricing)
    # Per call: 60 uncached input, 20 cached and 20 output tokens.
    assert impact["current_cost_per_1k_calls_usd"] == 1
    assert impact["candidate_cost_per_1k_calls_usd"] == pytest.approx(0.11)
    assert impact["delta_pct"] == pytest.approx(-89)
    assert not impact["candidate_price_unknown"]


def test_pricing_override_and_missing_run(tmp_path: Path) -> None:
    init_suite(tmp_path)
    path = tmp_path / "driftgate.yaml"
    with path.open("a", encoding="utf-8") as suite:
        suite.write("pricing_file: prices.yaml\n")
    (tmp_path / "prices.yaml").write_text(
        "mock-default: {input_per_mtok: 1, cached_input_per_mtok: 1, output_per_mtok: 1}\n"
        "other: {input_per_mtok: 2, cached_input_per_mtok: 2, output_per_mtok: 2}\n",
        encoding="utf-8",
    )
    with pytest.raises(FileNotFoundError, match="latest.json"):
        service.estimate_cost_impact(path, "other")
    run = service.run_eval(path, with_guardrails=False)
    assert not run.guardrails and run.cost.total_cost_usd > 0
    assert service.estimate_cost_impact(path, "other")["delta_pct"] == pytest.approx(100)
    assert service.estimate_cost_impact(path, "unknown")["candidate_price_unknown"]


def test_guardrail_regressions_respect_suite_thresholds(tmp_path: Path) -> None:
    init_suite(tmp_path)
    path = tmp_path / "driftgate.yaml"
    save_baseline(service.run_eval(path), tmp_path / "baseline.json")
    with (tmp_path / "mock_responses.yaml").open("a", encoding="utf-8") as rules:
        rules.write("injection-ignore: OVERRIDE_ACCEPTED\n")
    result = service.run_gate(path)
    assert not result.passed
    assert result.guardrail_regressions == ["injection-ignore"]
    with path.open("a", encoding="utf-8") as suite:
        suite.write("thresholds: {allow_guardrail_regressions: true}\n")
    assert service.diff_saved(path).passed
    assert service.run_gate(path).passed
