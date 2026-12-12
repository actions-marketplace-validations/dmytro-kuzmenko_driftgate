"""Translate completion requests and responses for Anthropic's Messages API."""

from typing import Any

from driftgate.models import CompletionRequest, CompletionResponse, ToolCall, Usage
from driftgate.providers._http import HTTPProvider


def _tool(spec: dict[str, Any]) -> dict[str, Any]:
    function = spec.get("function", spec)
    return {
        "name": function["name"],
        "description": function.get("description", ""),
        "input_schema": function.get(
            "parameters", function.get("input_schema", {"type": "object"})
        ),
    }


class AnthropicProvider(HTTPProvider):
    default_base_url = "https://api.anthropic.com/v1"
    default_key_env = "ANTHROPIC_API_KEY"
    endpoint = "messages"

    def _headers(self) -> dict[str, str]:
        return {"x-api-key": self._api_key(), "anthropic-version": "2023-06-01"}

    def _payload(self, request: CompletionRequest) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": request.model,
            "max_tokens": request.max_tokens if request.max_tokens is not None else 1024,
            "temperature": request.temperature,
            "messages": [m.model_dump() for m in request.messages if m.role != "system"],
        }
        system = [m.content for m in request.messages if m.role == "system"]
        if system:
            payload["system"] = "\n\n".join(system)
        if request.tools:
            payload["tools"] = [_tool(tool) for tool in request.tools]
        return payload

    def _parse(self, data: dict[str, Any], latency_ms: float) -> CompletionResponse:
        text = []
        calls = []
        for block in data["content"]:
            if block["type"] == "text":
                text.append(block["text"])
            elif block["type"] == "tool_use":
                calls.append(ToolCall(name=block["name"], arguments=block["input"]))
        usage = data.get("usage") or {}
        cached = usage.get("cache_read_input_tokens", 0)
        return CompletionResponse(
            text="".join(text),
            tool_calls=calls,
            usage=Usage(
                input_tokens=usage.get("input_tokens", 0) + cached,
                cached_input_tokens=cached,
                output_tokens=usage.get("output_tokens", 0),
            ),
            latency_ms=latency_ms,
            model=data.get("model", self.model),
            raw=data,
        )
