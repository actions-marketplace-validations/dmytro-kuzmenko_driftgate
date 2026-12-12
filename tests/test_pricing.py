"""Token prices and model matching."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from driftgate.models import Usage
from driftgate.pricing import ModelPrice, PricingRegistry


def test_cache_discount() -> None:
    pricing = PricingRegistry({"example": ModelPrice(10, 2, 20)})
    usage = Usage(input_tokens=1_000_000, cached_input_tokens=250_000, output_tokens=100_000)
    assert pricing.cost_usd("example", usage) == 10.0


def test_most_specific_prefix_and_glob() -> None:
    pricing = PricingRegistry()
    assert pricing.lookup("gpt-4o-mini-2024-07-18") == ModelPrice(0.15, 0.075, 0.6)
    assert pricing.lookup("openai/gpt-4o-mini") == pricing.lookup("gpt-4o-mini")
    assert pricing.lookup("claude-3-5-sonnet-20241022") == ModelPrice(3, 0.3, 15)
    assert pricing.lookup("anthropic/claude-3.5-sonnet") == ModelPrice(3, 0.3, 15)


@pytest.mark.parametrize("model", ["mock", "mock-test", "vllm/model", "local/model"])
def test_known_free(model: str) -> None:
    pricing = PricingRegistry()
    assert pricing.cost_usd(model, Usage(input_tokens=100, output_tokens=100)) == 0
    assert not pricing.lookup(model).unknown


def test_unknown_is_flagged() -> None:
    pricing = PricingRegistry()
    assert pricing.cost_usd("missing", Usage(input_tokens=100)) == 0
    assert pricing.lookup("missing").unknown


@pytest.mark.parametrize("filename", ["pricing.yaml", "pricing.json"])
def test_override(filename: str) -> None:
    path = Path(__file__).parent / "fixtures" / filename
    pricing = PricingRegistry.from_file(path)
    assert pricing.lookup("gpt-4o") == ModelPrice(2, 1, 4)
    assert pricing.lookup("claude-sonnet-4") == ModelPrice(3, 0.3, 15)
    assert PricingRegistry().lookup("gpt-4o") != pricing.lookup("gpt-4o")


def test_reject_negative_prices() -> None:
    with pytest.raises(ValidationError):
        ModelPrice(2, -1, 3)
