"""Adapters for model providers."""

from typing import Any

import httpx

from driftgate.models import ProviderConfig
from driftgate.providers.anthropic import AnthropicProvider
from driftgate.providers.base import Provider, ProviderError
from driftgate.providers.mock import MockProvider
from driftgate.providers.openai_compat import OpenAICompatProvider
from driftgate.providers.openrouter import OpenRouterProvider

__all__ = [
    "AnthropicProvider",
    "MockProvider",
    "OpenAICompatProvider",
    "OpenRouterProvider",
    "Provider",
    "ProviderError",
    "build_provider",
]

_HTTP_PROVIDERS = {
    "openai": OpenAICompatProvider,
    "openrouter": OpenRouterProvider,
    "anthropic": AnthropicProvider,
}


def build_provider(
    config: ProviderConfig,
    *,
    client: httpx.AsyncClient | None = None,
    mock_rules: dict[str, Any] | None = None,
) -> Provider:
    if config.kind == "mock":
        return MockProvider(config, rules=mock_rules)
    return _HTTP_PROVIDERS[config.kind](config, client=client)
