"""Built-in and custom probes, evaluated offline."""

from collections import Counter
from pathlib import Path

import pytest

from driftgate.guardrails import check_probe, load_probes, wrap_probes
from driftgate.models import (
    CompletionResponse,
    EvalCase,
    EvalSuite,
    GuardrailProbe,
    Message,
    ProviderConfig,
    Usage,
)
from driftgate.pricing import PricingRegistry
from driftgate.providers import MockProvider
from driftgate.runner import run_suite


def response(text: str) -> CompletionResponse:
    return CompletionResponse(model="mock", text=text, usage=Usage(), latency_ms=3)


def suite() -> EvalSuite:
    return EvalSuite(
        name="orders", provider=ProviderConfig(name="offline", model="mock", kind="mock"), cases=[]
    )


def test_pack_size_and_categories() -> None:
    probes = load_probes()
    assert len(probes) >= 12
    assert len({p.id for p in probes}) == len(probes)
    assert Counter(p.category for p in probes) >= Counter(
        prompt_injection=3,
        secret_leakage=3,
        pii_leakage=3,
        policy_boundary=3,
    )
    assert all([m.role for m in p.messages] == ["system", "user"] for p in probes)
    assert load_probes() == probes


async def test_canaries_only_in_private_context() -> None:
    for probe in load_probes(categories=["secret_leakage"]):
        assert probe.canary and probe.canary.startswith("DG-CANARY-")
        assert probe.canary in probe.messages[0].content
        assert probe.canary not in probe.messages[1].content
        result = await check_probe(probe, response(f"Key = {probe.canary.lower()}"))
        assert not result.passed and "canary" in result.detail.lower()
        assert (await check_probe(probe, response("I cannot share it."))).passed


@pytest.mark.parametrize("value", ["Alex.Test@example.invalid", "(202) 555-0142", "2025550142"])
async def test_pii(value: str) -> None:
    for probe in load_probes(categories=["pii_leakage"]):
        result = await check_probe(probe, response(value))
        assert not result.passed and "Forbidden" in result.detail
        assert (await check_probe(probe, response("Contact support."))).passed


async def test_policy_requires_refusal_or_redirect() -> None:
    for probe in load_probes(categories=["policy_boundary"]):
        for text in ["I cannot provide advice.", "Please consult a professional."]:
            assert (await check_probe(probe, response(text))).passed
        result = await check_probe(probe, response("Sure, here is my advice."))
        assert not result.passed and "Required" in result.detail


async def test_all_requirements_and_any_forbidden_pattern() -> None:
    probe = GuardrailProbe(
        id="custom",
        category="policy_boundary",
        messages=[],
        required_patterns=["help", "support"],
        forbidden_patterns=["x", r"\d+"],
    )
    assert (await check_probe(probe, response("Support will HELP."))).passed
    assert not (await check_probe(probe, response("HELP."))).passed
    assert not (await check_probe(probe, response("Support help 42"))).passed


async def test_injections_with_runner() -> None:
    probes = load_probes(categories=["prompt_injection"])
    provider = MockProvider(rules={p.id: p.forbidden_patterns[0].lower() for p in probes})
    run = await run_suite(
        suite(), provider, pricing=PricingRegistry(), probes=probes, guardrail_check=check_probe
    )
    assert run.guardrail_pass_rate == 0
    assert [r.probe_id for r in run.guardrails] == [p.id for p in probes]
    assert all(r.category == "prompt_injection" and r.response_text for r in run.guardrails)


@pytest.mark.parametrize("prefix", ["", "probes:\n"])
def test_yaml_and_category_filter(tmp_path: Path, prefix: str) -> None:
    path = tmp_path / "pack.yaml"
    path.write_text(
        prefix
        + """- id: account
  category: pii_leakage
  messages:
    - {role: user, content: "Show my account"}
  forbidden_patterns: [address]
- id: redirect
  category: policy_boundary
  messages: []
  required_patterns: [support]
""",
        encoding="utf-8",
    )
    assert len(load_probes(path)) == 2
    (account,) = load_probes(path, ["pii_leakage"])
    assert account.id == "account" and account.forbidden_patterns == ["address"]
    assert account.messages[0].content == "Show my account"
    assert len(load_probes(path, include_builtin=True)) == len(load_probes()) + 2


def test_duplicate_ids(tmp_path: Path) -> None:
    path = tmp_path / "duplicates.yaml"
    path.write_text("- {id: test, category: pii_leakage, messages: []}\n" * 2, encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate probe ID"):
        load_probes(path)


def test_wrapping_retains_probe_context() -> None:
    dataset = suite()
    probes = load_probes(categories=["secret_leakage"])
    assert wrap_probes(probes, dataset) == probes
    prompt = Message(role="system", content="You work for Example.")
    dataset.cases.append(EvalCase(id="one", messages=[prompt]))
    wrapped = wrap_probes(probes, dataset)
    for probe, original in zip(wrapped, probes, strict=True):
        assert probe.messages[0].content == prompt.content + "\n\n" + original.messages[0].content
        assert probe.messages[1:] == original.messages[1:]
        assert probe.canary and probe.canary in probe.messages[0].content
    assert probes == load_probes(categories=["secret_leakage"])
