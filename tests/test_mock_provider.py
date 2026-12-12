"""Offline fixture matching and deterministic fallback behavior."""

from pathlib import Path

import pytest

from driftgate.models import CompletionRequest, Message, ProviderConfig, ToolCall, Usage
from driftgate.providers import MockProvider, ProviderError, build_provider


def prompt(user: str, case_id: str | None = None) -> CompletionRequest:
    return CompletionRequest(
        model="mock-1",
        case_id=case_id,
        messages=[
            Message(role="user", content="old message"),
            Message(role="user", content=user),
            Message(role="assistant", content="prefill"),
        ],
    )


async def test_case_id_wins_and_returns_independent_replies() -> None:
    config = ProviderConfig(name="fixture", kind="mock", model="mock-1")
    provider = build_provider(
        config,
        mock_rules={
            "contains:city": "message",
            "capital": {
                "text": "Rome",
                "tool_calls": [{"name": "lookup", "arguments": {"id": 1}}],
                "usage": {"input_tokens": 12, "cached_input_tokens": 10, "output_tokens": 1},
                "latency_ms": 0,
            },
        },
    )
    assert isinstance(provider, MockProvider)
    assert provider.name == "fixture"
    request = prompt("city", "capital")
    first = await provider.complete(request)
    assert first.text == "Rome"
    assert first.usage == Usage(input_tokens=12, cached_input_tokens=10, output_tokens=1)
    assert first.latency_ms == 0
    assert first.tool_calls == [ToolCall(name="lookup", arguments={"id": 1})]
    first.usage.input_tokens = 20
    first.tool_calls[0].arguments.clear()
    second = await provider.complete(request)
    assert second.usage.input_tokens == 12
    assert second.tool_calls[0].arguments == {"id": 1}


async def test_patterns_match_last_user_message_in_order() -> None:
    provider = MockProvider(
        rules={
            "contains:old": "wrong",
            "contains:a.b": "literal",
            r"regex:^a.b\d+$": "pattern",
            "contains:error": {"error": "failed"},
        }
    )
    assert (await provider.complete(prompt("a.b123"))).text == "literal"
    assert (await provider.complete(prompt("axb123"))).text == "pattern"
    assert (await provider.complete(prompt("other"))).text == "Echo: other"
    with pytest.raises(ProviderError, match="failed"):
        await provider.complete(prompt("error"))


async def test_fallback_is_stable_across_instances() -> None:
    request = CompletionRequest(model="mock-1", messages=[Message(role="user", content="hello")])
    result = await MockProvider().complete(request)
    assert result == await MockProvider().complete(request)
    assert result.text == "Echo: hello"
    assert result.model == request.model
    assert result.usage == Usage(input_tokens=2, output_tokens=3)
    assert result.latency_ms > 0
    assert (
        await MockProvider().complete(CompletionRequest(model="mock-1", messages=[]))
    ).usage.input_tokens == 0


@pytest.mark.parametrize("filename", ["mock_responses.yaml", "mock_responses.json"])
async def test_load_rules(filename: str) -> None:
    path = Path(__file__).parent / "fixtures" / filename
    result = await MockProvider.from_file(path).complete(prompt("hello", "city"))
    assert result.text == "Roma"
    assert result.latency_ms == 10
