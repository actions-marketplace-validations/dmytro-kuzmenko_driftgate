"""HTTP transport shared by the chat and messages APIs."""

import asyncio
import os
import time
from abc import ABC, abstractmethod
from contextlib import nullcontext
from typing import Any

import httpx

from driftgate.models import CompletionRequest, CompletionResponse, ProviderConfig
from driftgate.providers.base import ProviderError, Sleep, with_retry


class HTTPProvider(ABC):
    default_base_url: str
    default_key_env: str
    endpoint: str

    def __init__(
        self,
        config: ProviderConfig,
        *,
        client: httpx.AsyncClient | None = None,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self.name = config.name
        self.model = config.model
        self.config = config
        self.client = client
        self.sleep = sleep
        base = (config.base_url or self.default_base_url).rstrip("/")
        if not httpx.URL(base).path.strip("/"):
            base += "/v1"
        self.url = f"{base}/{self.endpoint}"

    def _api_key(self, *, optional: bool = False) -> str:
        if optional and self.config.api_key_env is None:
            return ""
        variable = self.config.api_key_env or self.default_key_env
        key = os.getenv(variable, "")
        if not key and not optional:
            raise ProviderError(f"Missing API key in {variable}")
        return key

    @abstractmethod
    def _headers(self) -> dict[str, str]: ...

    @abstractmethod
    def _payload(self, request: CompletionRequest) -> dict[str, Any]: ...

    @abstractmethod
    def _parse(self, data: dict[str, Any], latency_ms: float) -> CompletionResponse: ...

    async def _post(
        self, client: httpx.AsyncClient, headers: dict[str, str], payload: dict[str, Any]
    ) -> httpx.Response:
        try:
            response = await client.post(
                self.url, json=payload, headers=headers, timeout=self.config.timeout_s
            )
        except (httpx.TimeoutException, TimeoutError) as exc:
            raise ProviderError("Provider request timed out", retryable=True) from exc
        except httpx.RequestError as exc:
            raise ProviderError(str(exc)) from exc
        if not response.is_success:
            status = response.status_code
            raise ProviderError(
                f"HTTP {status}: {response.text[:500]}",
                status_code=status,
                retryable=status == 429 or 500 <= status < 600,
            )
        return response

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        headers = self._headers() | self.config.extra_headers
        payload = self._payload(request)
        # Borrowed clients stay open. An owned client lives through all attempts.
        async with (
            nullcontext(self.client) if self.client is not None else httpx.AsyncClient()
        ) as client:
            start = time.perf_counter()
            response = await with_retry(
                lambda: self._post(client, headers, payload), sleep=self.sleep
            )
            latency_ms = (time.perf_counter() - start) * 1000
        try:
            return self._parse(response.json(), latency_ms)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise ProviderError(f"Invalid response from {self.name}: {exc}") from exc
