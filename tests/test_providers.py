"""Exercise provider APIs with an in-memory HTTP transport."""

import json
from typing import Any

import httpx
import pytest

from driftgate.models import CompletionRequest, Message, ProviderConfig, ToolCall, Usage
from driftgate.providers import (
    AnthropicProvider,
    OpenAICompatProvider,
    OpenRouterProvider,
    ProviderError,
    build_provider,
)

CHAT = {"choices": [{"message": {"content": "Rome"}}]}


@pytest.fixture
def prompt() -> CompletionRequest:
    return CompletionRequest(
        case_id="city",
        model="test",
        messages=[
            Message(role="system", content="Be brief."),
            Message(role="user", content="Capital of Italy?"),
        ],
        temperature=0.25,
        max_tokens=50,
        tools=[
            {
                "type": "function",
                "function": {
                    "name": "lookup",
                    "description": "Look up a city.",
                    "parameters": {"type": "object"},
                },
            }
        ],
    )


async def test_openai(monkeypatch: pytest.MonkeyPatch, prompt: CompletionRequest) -> None:
    monkeypatch.setenv("TEST_KEY", "secret")
    config = ProviderConfig(
        name="main", kind="openai", model="test", api_key_env="TEST_KEY", timeout_s=7
    )
    prompt.response_format = {"type": "json_object"}
    data = {
        "model": "test-version",
        "choices": [
            {
                "message": {
                    "content": "Rome",
                    "tool_calls": [{"function": {"name": "lookup", "arguments": '{"id": 1}'}}],
                }
            }
        ],
        "usage": {
            "prompt_tokens": 12,
            "completion_tokens": 4,
            "prompt_tokens_details": {"cached_tokens": 5},
        },
    }

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url == "https://api.openai.com/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer secret"
        assert request.extensions["timeout"]["read"] == 7
        assert json.loads(request.content) == prompt.model_dump(exclude={"case_id"})
        return httpx.Response(200, json=data)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        provider = build_provider(config, client=client)
        assert isinstance(provider, OpenAICompatProvider)
        result = await provider.complete(prompt)
        assert not client.is_closed
    assert result.text == "Rome"
    assert result.model == "test-version"
    assert result.tool_calls == [ToolCall(name="lookup", arguments={"id": 1})]
    assert result.usage == Usage(input_tokens=12, cached_input_tokens=5, output_tokens=4)
    assert result.raw == data
    assert result.latency_ms >= 0


@pytest.mark.parametrize(
    "base", ["http://localhost:8000", "http://127.0.0.1:8000/v1/", "http://vllm/v1"]
)
async def test_keyless_local(
    monkeypatch: pytest.MonkeyPatch, base: str, prompt: CompletionRequest
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    config = ProviderConfig(name="local", kind="openai", model="test", base_url=base)

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        assert "Authorization" not in request.headers
        assert "response_format" not in json.loads(request.content)
        return httpx.Response(200, json=CHAT)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        result = await OpenAICompatProvider(config, client=client).complete(prompt)
    assert result.text == "Rome"
    assert result.usage == Usage()


async def test_missing_remote_key(
    monkeypatch: pytest.MonkeyPatch, prompt: CompletionRequest
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    config = ProviderConfig(
        name="remote", kind="openai", model="test", base_url="https://localhost.example/v1"
    )

    def unexpected(request: httpx.Request) -> httpx.Response:
        pytest.fail("A key is required before sending any request")

    async with httpx.AsyncClient(transport=httpx.MockTransport(unexpected)) as client:
        with pytest.raises(ProviderError, match="OPENAI_API_KEY"):
            await build_provider(config, client=client).complete(prompt)


async def test_openrouter(monkeypatch: pytest.MonkeyPatch, prompt: CompletionRequest) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "router")
    config = ProviderConfig(
        name="router",
        kind="openrouter",
        model="test",
        extra_headers={"HTTP-Referer": "https://example.test", "X-Title": "Driftgate"},
    )

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url == "https://openrouter.ai/api/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer router"
        assert request.headers["HTTP-Referer"] == "https://example.test"
        assert request.headers["X-Title"] == "Driftgate"
        return httpx.Response(200, json=CHAT)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        provider = build_provider(config, client=client)
        assert isinstance(provider, OpenRouterProvider)
        assert (await provider.complete(prompt)).text == "Rome"


async def test_anthropic(monkeypatch: pytest.MonkeyPatch, prompt: CompletionRequest) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    config = ProviderConfig(name="claude", kind="anthropic", model="test")
    prompt.messages.insert(1, Message(role="system", content="Use tools."))

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url == "https://api.anthropic.com/v1/messages"
        assert request.method == "POST"
        assert request.headers["x-api-key"] == "secret"
        assert request.headers["anthropic-version"] == "2023-06-01"
        assert json.loads(request.content) == {
            "model": "test",
            "temperature": 0.25,
            "max_tokens": 50,
            "system": "Be brief.\n\nUse tools.",
            "messages": [{"role": "user", "content": "Capital of Italy?"}],
            "tools": [
                {
                    "name": "lookup",
                    "description": "Look up a city.",
                    "input_schema": {"type": "object"},
                }
            ],
        }
        return httpx.Response(
            200,
            json={
                "content": [
                    {"type": "text", "text": "Ro"},
                    {"type": "tool_use", "name": "lookup", "input": {"id": 1}},
                    {"type": "text", "text": "me"},
                ],
                "usage": {"input_tokens": 12, "output_tokens": 3, "cache_read_input_tokens": 8},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        provider = build_provider(config, client=client)
        assert isinstance(provider, AnthropicProvider)
        result = await provider.complete(prompt)
    assert result.text == "Rome"
    assert result.tool_calls == [ToolCall(name="lookup", arguments={"id": 1})]
    assert result.usage == Usage(input_tokens=20, cached_input_tokens=8, output_tokens=3)


@pytest.mark.parametrize(
    ("status", "failures", "delays"),
    [(429, 1, [1]), (503, 2, [1, 2]), (500, 3, [1, 2]), (None, 3, [1, 2]), (400, 1, [])],
)
async def test_retries(
    prompt: CompletionRequest, status: int | None, failures: int, delays: list[int]
) -> None:
    config = ProviderConfig(name="test", kind="openai", model="test", base_url="http://localhost")
    attempts = 0
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts > failures:
            return httpx.Response(200, json=CHAT)
        if status is None:
            raise httpx.ReadTimeout("too slow")
        return httpx.Response(status, text="failed")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        provider = OpenAICompatProvider(config, client=client, sleep=sleep)
        if failures > len(delays):
            with pytest.raises(ProviderError) as exc:
                await provider.complete(prompt)
            assert exc.value.status_code == status
            assert exc.value.retryable == bool(delays)
        else:
            assert (await provider.complete(prompt)).text == "Rome"
    assert waits == delays
    assert attempts == 1 + len(waits)


@pytest.mark.parametrize(
    "body",
    [
        {"choices": []},
        {"choices": [{"message": {}}]},
        {"choices": [{"message": {"tool_calls": [{"function": {"name": "f", "arguments": "{"}}]}}]},
    ],
)
async def test_invalid_response(prompt: CompletionRequest, body: dict[str, Any]) -> None:
    config = ProviderConfig(name="test", kind="openai", model="test", base_url="http://localhost")
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=body))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(ProviderError, match="Invalid response") as exc:
            await build_provider(config, client=client).complete(prompt)
        assert not exc.value.retryable


async def test_local_tool_only_reply(
    monkeypatch: pytest.MonkeyPatch, prompt: CompletionRequest
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "remote-only")
    config = ProviderConfig(name="local", kind="openai", model="test", base_url="http://localhost")

    def handle(request: httpx.Request) -> httpx.Response:
        assert "Authorization" not in request.headers
        call = {"function": {"name": "lookup", "arguments": "{}"}}
        message = {"content": None, "tool_calls": [call]}
        return httpx.Response(200, json={"choices": [{"message": message}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        result = await build_provider(config, client=client).complete(prompt)
    assert result.text == ""
    assert result.tool_calls == [ToolCall(name="lookup")]


async def test_connection_error(prompt: CompletionRequest) -> None:
    config = ProviderConfig(name="local", kind="openai", model="test", base_url="http://localhost")

    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("unavailable")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(ProviderError, match="unavailable") as exc:
            await build_provider(config, client=client).complete(prompt)
    assert exc.value.status_code is None
    assert not exc.value.retryable
