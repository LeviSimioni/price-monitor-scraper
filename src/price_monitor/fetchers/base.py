"""Fetcher abstraction and shared async rate limiter."""

from __future__ import annotations

import asyncio
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Self


@dataclass(frozen=True, slots=True)
class FetchResult:
    """Raw HTML response returned by a fetcher."""

    url: str
    status_code: int
    html: str


class RetryableFetchError(RuntimeError):
    """Raised on transient HTTP/browser failures that should trigger exponential backoff."""


class AsyncRateLimiter:
    """Polite async rate limiter enforcing a minimum spacing between requests."""

    def __init__(self, requests_per_second: float) -> None:
        if requests_per_second <= 0:
            raise ValueError("requests_per_second must be positive")
        self._interval = 1.0 / requests_per_second
        self._lock = asyncio.Lock()
        self._next_allowed = 0.0

    async def acquire(self) -> None:
        async with self._lock:
            now = time.monotonic()
            if now < self._next_allowed:
                await asyncio.sleep(self._next_allowed - now)
                now = time.monotonic()
            self._next_allowed = now + self._interval


class AsyncFetcher(ABC):
    """Interface implemented by HTTP and headless-browser page fetchers."""

    name: str = "base"

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> None:
        await self.close()

    @abstractmethod
    async def fetch(self, url: str) -> FetchResult:
        """Fetch a single URL and return its HTML document."""

    async def close(self) -> None:
        """Release underlying network or browser resources."""
        return None
