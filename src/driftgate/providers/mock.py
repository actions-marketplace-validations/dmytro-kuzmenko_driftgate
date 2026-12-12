"""Deterministic completions for offline runs."""

import hashlib
import math
import re
from pathlib import Path
from typing import Any, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field

from driftgate.models import CompletionRequest, CompletionResponse, ProviderConfig, ToolCall, Usage
from driftgate.providers.base import ProviderError


class _Reply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    usage: Usage | None = None
    latency_ms: float | None = Field(default=None, ge=0)
    error: str | None = None


class MockProvider:
    """Match case IDs first, then contains: and regex: keys in file order."""

    def __init__(
        self, config: ProviderConfig | None = None, *, rules: dict[str, Any] | None = None
    ) -> None:
        self.name = config.name if config else "mock"
        self.model = config.model if config else "mock-default"
        self._cases: dict[str, _Reply] = {}
        self._patterns: list[tuple[re.Pattern[str], _Reply]] = []
        for key, value in (rules or {}).items():
            if not isinstance(key, str):
                raise ValueError(f"Mock rule key must be a string: {key!r}")
            reply = _Reply(text=value) if isinstance(value, str) else _Reply.model_validate(value)
            if key.startswith("contains:"):
                pattern = re.escape(key.removeprefix("contains:"))
            elif key.startswith("regex:"):
                pattern = key.removeprefix("regex:")
            else:
                self._cases[key] = reply
                continue
            self._patterns.append((re.compile(pattern), reply))

    @classmethod
    def from_file(cls, path: str | Path, *, config: ProviderConfig | None = None) -> Self:
        """Read a YAML or JSON mapping of match keys to replies."""
        rules = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        if not isinstance(rules, dict):
            raise ValueError("Mock rules must be a mapping")
        return cls(config, rules=rules)

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        user = next((m.content for m in reversed(request.messages) if m.role == "user"), "")
        reply = self._cases.get(request.case_id) if request.case_id is not None else None
        if reply is None:
            reply = next(
                (r for pattern, r in self._patterns if pattern.search(user)),
                _Reply(text=f"Echo: {user}"),
            )
        if reply.error is not None:
            raise ProviderError(reply.error)

        prompt = "\n".join(m.content for m in request.messages)
        latency = reply.latency_ms
        if latency is None:
            latency = 10 + hashlib.sha256(prompt.encode()).digest()[0] % 91
        return CompletionResponse(
            model=request.model,
            text=reply.text,
            tool_calls=[call.model_copy(deep=True) for call in reply.tool_calls],
            usage=reply.usage.model_copy()
            if reply.usage
            else Usage(
                input_tokens=math.ceil(len(prompt) / 4),
                output_tokens=math.ceil(len(reply.text) / 4),
            ),
            latency_ms=latency,
        )
