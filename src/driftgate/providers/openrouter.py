"""OpenRouter accepts HTTP-Referer and X-Title in ProviderConfig.extra_headers."""

from driftgate.providers.openai_compat import OpenAICompatProvider


class OpenRouterProvider(OpenAICompatProvider):
    default_base_url = "https://openrouter.ai/api/v1"
    default_key_env = "OPENROUTER_API_KEY"
