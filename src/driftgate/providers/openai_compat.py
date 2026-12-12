"""OpenAI chat completions, including local vLLM servers."""

import json
from typing import Any

import httpx

from driftgate.models import CompletionRequest, CompletionResponse, ToolCall, Usage
from driftgate.providers._http import HTTPProvider


class OpenAICompatProvider(HTTPProvider):
    default_base_url = "https://api.openai.com/v1"
    default_key_env = "OPENAI_API_KEY"
    endpoint = "chat/completions"

    def _headers(self) -> dict[str, str]:
        host = httpx.URL(self.url).host
        key = self._api_key(optional=host in {"localhost", "127.0.0.1", "::1", "0.0.0.0", "vllm"})
        return {"Authorization": f"Bearer {key}"} if key else {}

    def _payload(self, request: CompletionRequest) -> dict[str, Any]:
        return request.model_dump(exclude={"case_id"}, exclude_none=True)

    def _parse(self, data: dict[str, Any], latency_ms: float) -> CompletionResponse:
        message = data["choices"][0]["message"]
        if "content" not in message and not message.get("tool_calls"):
            raise ValueError("Missing message content and tool calls")
        calls = []
        for call in message.get("tool_calls") or []:
            function = call["function"]
            arguments = function["arguments"]
            calls.append(
                ToolCall(
                    name=function["name"],
                    arguments=json.loads(arguments) if isinstance(arguments, str) else arguments,
                )
            )
        usage = data.get("usage") or {}
        details = usage.get("prompt_tokens_details") or {}
        return CompletionResponse(
            text=message.get("content") or "",
            tool_calls=calls,
            usage=Usage(
                input_tokens=usage.get("prompt_tokens", 0),
                cached_input_tokens=details.get("cached_tokens", 0),
                output_tokens=usage.get("completion_tokens", 0),
            ),
            latency_ms=latency_ms,
            model=data.get("model", self.model),
            raw=data,
        )
