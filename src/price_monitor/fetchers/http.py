"""Async HTTP fetcher built on httpx with tenacity exponential backoff and rate limiting."""

from __future__ import annotations

import asyncio
import logging

import httpx
from tenacity import (
    AsyncRetrying,
    RetryCallState,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

from price_monitor.fetchers.base import AsyncFetcher, AsyncRateLimiter, FetchResult, RetryableFetchError

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


class HttpxFetcher(AsyncFetcher):
    """Async HTTP fetcher with polite rate limiting, concurrency bounds, and backoff retries."""

    name = "http"

    def __init__(
        self,
        *,
        concurrency: int = 5,
        requests_per_second: float = 5.0,
        timeout_seconds: float = 20.0,
        max_retries: int = 3,
        user_agent: str = "PriceMonitorScraper/0.1",
    ) -> None:
        self._semaphore = asyncio.Semaphore(concurrency)
        self._rate_limiter = AsyncRateLimiter(requests_per_second)
        self._max_retries = max_retries
        self._client = httpx.AsyncClient(
            follow_redirects=True,
            timeout=httpx.Timeout(timeout_seconds),
            headers={
                "User-Agent": user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            },
        )

    def _log_retry(self, state: RetryCallState) -> None:
        exc = state.outcome.exception() if state.outcome else None
        logger.warning(
            "Retrying HTTP request after transient error",
            extra={
                "event": "http_retry",
                "attempt": state.attempt_number,
                "error": str(exc),
            },
        )

    async def fetch(self, url: str) -> FetchResult:
        async for attempt in AsyncRetrying(
            stop=stop_after_attempt(self._max_retries),
            wait=wait_exponential_jitter(initial=0.5, max=10.0),
            retry=retry_if_exception_type(
                (httpx.TimeoutException, httpx.NetworkError, RetryableFetchError)
            ),
            before_sleep=self._log_retry,
            reraise=True,
        ):
            with attempt:
                async with self._semaphore:
                    await self._rate_limiter.acquire()
                    response = await self._client.get(url)

                    if response.status_code in _RETRYABLE_STATUS_CODES:
                        raise RetryableFetchError(
                            f"HTTP {response.status_code} received for {url}"
                        )

                    response.raise_for_status()
                    # Decode as UTF-8 explicitly to prevent mojibake when servers omit charset.
                    html = response.content.decode("utf-8", errors="replace")
                    return FetchResult(
                        url=str(response.url),
                        status_code=response.status_code,
                        html=html,
                    )

        raise RetryableFetchError(f"Exhausted retries fetching {url}")

    async def close(self) -> None:
        await self._client.aclose()
