"""Provider contracts and retry policy."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Protocol, TypeVar

from driftgate.models import CompletionRequest, CompletionResponse


class Provider(Protocol):
    name: str
    model: str

    async def complete(self, request: CompletionRequest) -> CompletionResponse: ...


class ProviderError(Exception):
    def __init__(
        self, message: str, *, status_code: int | None = None, retryable: bool = False
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


Sleep = Callable[[float], Awaitable[None]]
T = TypeVar("T")


async def with_retry(operation: Callable[[], Awaitable[T]], *, sleep: Sleep = asyncio.sleep) -> T:
    """Retry transient failures twice, waiting one second and then two seconds."""
    retries = 0
    while True:
        try:
            return await operation()
        except ProviderError as exc:
            if not exc.retryable or retries >= 2:
                raise
        await sleep(2**retries)
        retries += 1
