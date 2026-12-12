"""Calculate inference costs from token usage."""

from collections.abc import Mapping
from dataclasses import field
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Self

import yaml
from pydantic import ConfigDict, NonNegativeFloat, TypeAdapter
from pydantic.dataclasses import dataclass

from driftgate.models import Usage


@dataclass(frozen=True, config=ConfigDict(extra="forbid", allow_inf_nan=False))
class ModelPrice:
    """USD per million tokens. Unknown prices are flagged separately from free models."""

    input_per_mtok: NonNegativeFloat
    cached_input_per_mtok: NonNegativeFloat
    output_per_mtok: NonNegativeFloat
    unknown: bool = field(default=False, kw_only=True)


_FREE = ModelPrice(0, 0, 0)
_UNKNOWN = ModelPrice(0, 0, 0, unknown=True)
_SONNET = ModelPrice(3, 0.30, 15)
_GPT_4O = ModelPrice(2.50, 1.25, 10)
_GPT_4O_MINI = ModelPrice(0.15, 0.075, 0.60)

# List prices, verify before relying on them.
_DEFAULTS = {
    "gpt-4o": _GPT_4O,
    "gpt-4o-mini": _GPT_4O_MINI,
    "gpt-4.1": ModelPrice(2, 0.50, 8),
    "gpt-4.1-mini": ModelPrice(0.40, 0.10, 1.60),
    "claude-3-5-sonnet": _SONNET,
    "claude-3-7-sonnet": _SONNET,
    "claude-sonnet-4": _SONNET,
    "openai/gpt-4o": _GPT_4O,
    "openai/gpt-4o-mini": _GPT_4O_MINI,
    "anthropic/claude-3.5-sonnet": _SONNET,
    "anthropic/claude-sonnet-4": _SONNET,
    "mock": _FREE,
    "mock-*": _FREE,
    "local/*": _FREE,
    "vllm/*": _FREE,
    "vllm-*": _FREE,
}


def _match(model: str, table: Mapping[str, ModelPrice]) -> ModelPrice | None:
    if model in table:
        return table[model]
    for key in sorted(table, key=len, reverse=True):
        if model.startswith(key + "-") or fnmatchcase(model, key):
            return table[key]
    return None


class PricingRegistry:
    """Overrides take precedence over defaults. Longer matches win within each table."""

    def __init__(self, overrides: Mapping[str, ModelPrice] | None = None) -> None:
        self._overrides = dict(overrides or {})

    @classmethod
    def from_file(cls, path: str | Path) -> Self:
        """Load a YAML or JSON mapping of model names or globs to rates."""
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        return cls(TypeAdapter(dict[str, ModelPrice]).validate_python(data))

    def lookup(self, model: str) -> ModelPrice:
        return _match(model, self._overrides) or _match(model, _DEFAULTS) or _UNKNOWN

    def cost_usd(self, model: str, usage: Usage) -> float:
        price = self.lookup(model)
        cached = min(usage.cached_input_tokens, usage.input_tokens)
        return (
            (usage.input_tokens - cached) * price.input_per_mtok
            + cached * price.cached_input_per_mtok
            + usage.output_tokens * price.output_per_mtok
        ) / 1_000_000
