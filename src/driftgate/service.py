"""Run suites, compare results and estimate costs for both front ends."""

import asyncio
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter

from driftgate.baseline import diff, load_baseline
from driftgate.config import LoadedSuite, file_errors, load_suite
from driftgate.graders import make_grade_fn
from driftgate.guardrails import check_probe, load_probes, wrap_probes
from driftgate.models import (
    BaselineDiff,
    BaselineSnapshot,
    GateThresholds,
    GuardrailCategory,
    GuardrailProbe,
    ProviderConfig,
    RunResult,
    Usage,
)
from driftgate.pricing import PricingRegistry
from driftgate.providers import MockProvider, Provider, build_provider
from driftgate.runner import run_suite
from driftgate.stats import percent_change

SuiteSource = str | Path | LoadedSuite


def _load(source: SuiteSource) -> LoadedSuite:
    return source if isinstance(source, LoadedSuite) else load_suite(source)


def _provider(config: ProviderConfig, rules: Path | None) -> Provider:
    if config.kind == "mock" and rules:
        with file_errors(rules):
            return MockProvider.from_file(rules, config=config)
    return build_provider(config)


def _pricing(path: Path | None) -> PricingRegistry:
    if path is None:
        return PricingRegistry()
    with file_errors(path):
        return PricingRegistry.from_file(path)


def _probes(loaded: LoadedSuite, categories: list[str] | None) -> list[GuardrailProbe]:
    options = loaded.guardrails
    selected = options.categories
    if categories is not None:
        selected = TypeAdapter(list[GuardrailCategory]).validate_python(categories)
    with file_errors(options.probes_file or loaded.suite_path):
        probes = load_probes(options.probes_file, selected)
    return wrap_probes(probes, loaded.suite, system_prompt=loaded.system_prompt)


def _save_run(loaded: LoadedSuite, run: RunResult) -> None:
    latest = loaded.latest_path
    archive = latest.parent / "runs"
    archive.mkdir(parents=True, exist_ok=True)
    timestamp = run.started_at.strftime("%Y%m%dT%H%M%S.%fZ")
    content = run.model_dump_json(indent=2) + "\n"
    (archive / f"{timestamp}.json").write_text(content, encoding="utf-8")
    latest.write_text(content, encoding="utf-8")


async def evaluate(
    suite_path: SuiteSource,
    *,
    model_override: str | None = None,
    provider_override: ProviderConfig | str | None = None,
    with_guardrails: bool = True,
    probes_only: bool = False,
    categories: list[str] | None = None,
) -> RunResult:
    """Run on the caller's event loop so MCP can await provider calls directly."""
    loaded = _load(suite_path)
    enabled = probes_only or (with_guardrails and loaded.guardrails.enabled)
    probes = _probes(loaded, categories) if enabled else []
    suite = loaded.suite
    config = provider_override or suite.provider
    if isinstance(config, str):
        config = ProviderConfig.model_validate(
            {"name": config, "kind": config, "model": suite.provider.model}
        )
    if model_override is not None:
        config = config.model_copy(update={"model": model_override})
    judge = None
    if probes_only:
        suite = suite.model_copy(update={"cases": []})
    elif suite.judge:
        judge = _provider(suite.judge, loaded.mock_responses)
    run = await run_suite(
        suite,
        _provider(config, loaded.mock_responses),
        pricing=_pricing(loaded.pricing_file),
        grade=make_grade_fn(judge),
        probes=probes,
        guardrail_check=check_probe,
    )
    _save_run(loaded, run)
    return run


def run_eval(
    suite_path: SuiteSource = "driftgate.yaml",
    *,
    model_override: str | None = None,
    provider_override: ProviderConfig | str | None = None,
    with_guardrails: bool = True,
) -> RunResult:
    """Evaluate the dataset and any enabled guardrails."""
    return asyncio.run(
        evaluate(
            suite_path,
            model_override=model_override,
            provider_override=provider_override,
            with_guardrails=with_guardrails,
        )
    )


def run_guardrails_only(
    suite_path: SuiteSource = "driftgate.yaml",
    *,
    categories: list[str] | None = None,
    model_override: str | None = None,
    provider_override: ProviderConfig | str | None = None,
) -> RunResult:
    """Explicitly run probes without evaluating cases or calling the judge."""
    return asyncio.run(
        evaluate(
            suite_path,
            model_override=model_override,
            provider_override=provider_override,
            categories=categories,
            probes_only=True,
        )
    )


def load_run(path: str | Path) -> RunResult:
    source = Path(path)
    with file_errors(source):
        return RunResult.model_validate_json(source.read_bytes())


def _snapshot(baseline_path: str | Path) -> BaselineSnapshot:
    with file_errors(Path(baseline_path)):
        return load_baseline(baseline_path)


def run_gate(suite_path: SuiteSource, baseline_path: str | Path | None = None) -> BaselineDiff:
    """Validate the baseline before making potentially billable calls."""
    loaded = _load(suite_path)
    baseline = _snapshot(baseline_path or loaded.baseline_path)
    return diff(baseline, run_eval(loaded), loaded.suite.thresholds)


def diff_against_baseline(
    run_or_path: RunResult | str | Path, baseline_path: str | Path, thresholds: GateThresholds
) -> BaselineDiff:
    """Compare a completed run with a committed snapshot."""
    baseline = _snapshot(baseline_path)
    run = run_or_path if isinstance(run_or_path, RunResult) else load_run(run_or_path)
    return diff(baseline, run, thresholds)


def diff_saved(
    suite_path: SuiteSource,
    baseline_path: str | Path | None = None,
    run_path: str | Path | None = None,
) -> BaselineDiff:
    """Use suite defaults for omitted file paths and thresholds."""
    loaded = _load(suite_path)
    return diff_against_baseline(
        run_path or loaded.latest_path,
        baseline_path or loaded.baseline_path,
        loaded.suite.thresholds,
    )


def estimate_cost_impact(
    suite_path: SuiteSource | RunResult,
    candidate_model: str,
    run_path: str | Path | None = None,
    *,
    pricing: PricingRegistry | None = None,
) -> dict[str, Any]:
    """Re-price recorded usage, including probes, without calling a provider."""
    if isinstance(suite_path, RunResult):
        run = suite_path
    else:
        loaded = _load(suite_path)
        run = load_run(run_path or loaded.latest_path)
        pricing = pricing or _pricing(loaded.pricing_file)
    pricing = pricing or PricingRegistry()
    cost = run.cost
    usage = Usage(
        input_tokens=cost.input_tokens,
        cached_input_tokens=cost.cached_input_tokens,
        output_tokens=cost.output_tokens,
    )
    current = cost.cost_per_1k_calls_usd
    total = pricing.cost_usd(candidate_model, usage)
    candidate = total / cost.calls * 1000 if cost.calls else 0.0
    return {
        "current_model": run.model,
        "candidate_model": candidate_model,
        "current_cost_per_1k_calls_usd": current,
        "candidate_cost_per_1k_calls_usd": candidate,
        "delta_pct": percent_change(current, candidate),
        "candidate_price_unknown": pricing.lookup(candidate_model).unknown,
    }
