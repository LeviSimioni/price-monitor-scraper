"""Optional Playwright headless-browser fetcher for JavaScript-rendered storefronts."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from tenacity import (
    AsyncRetrying,
    RetryCallState,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

from price_monitor.fetchers.base import (
    AsyncFetcher,
    AsyncRateLimiter,
    FetchResult,
    RetryableFetchError,
)

logger = logging.getLogger(__name__)


class PlaywrightFetcher(AsyncFetcher):
    """Async headless Chromium fetcher supporting client-side rendered catalogs."""

    name = "playwright"

    def __init__(
        self,
        *,
        concurrency: int = 2,
        requests_per_second: float = 2.0,
        timeout_seconds: float = 30.0,
        max_retries: int = 3,
        user_agent: str = "PriceMonitorScraper/0.1",
        wait_until: str = "domcontentloaded",
    ) -> None:
        self._semaphore = asyncio.Semaphore(concurrency)
        self._rate_limiter = AsyncRateLimiter(requests_per_second)
        self._timeout_ms = int(timeout_seconds * 1000)
        self._max_retries = max_retries
        self._user_agent = user_agent
        self._wait_until = wait_until
        self._playwright: Any = None
        self._browser: Any = None
        self._context: Any = None

    async def _ensure_browser(self) -> None:
        if self._context is not None:
            return
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise RuntimeError(
                "Playwright is not installed. Install with: "
                "pip install -e '.[browser]' && playwright install chromium"
            ) from exc

        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(headless=True)
        self._context = await self._browser.new_context(user_agent=self._user_agent)

    def _log_retry(self, state: RetryCallState) -> None:
        exc = state.outcome.exception() if state.outcome else None
        logger.warning(
            "Retrying browser navigation after transient error",
            extra={
                "event": "playwright_retry",
                "attempt": state.attempt_number,
                "error": str(exc),
            },
        )

    async def fetch(self, url: str) -> FetchResult:
        await self._ensure_browser()

        async for attempt in AsyncRetrying(
            stop=stop_after_attempt(self._max_retries),
            wait=wait_exponential_jitter(initial=0.75, max=10.0),
            retry=retry_if_exception_type(RetryableFetchError),
            before_sleep=self._log_retry,
            reraise=True,
        ):
            with attempt:
                async with self._semaphore:
                    await self._rate_limiter.acquire()
                    page = await self._context.new_page()
                    try:
                        response = await page.goto(
                            url,
                            wait_until=self._wait_until,
                            timeout=self._timeout_ms,
                        )
                        status = response.status if response else 0
                        if status in {429, 500, 502, 503, 504} or status == 0:
                            raise RetryableFetchError(f"Browser received HTTP {status} for {url}")
                        if status >= 400:
                            raise RuntimeError(f"Non-retryable HTTP {status} for {url}")
                        html = await page.content()
                        return FetchResult(url=page.url, status_code=status, html=html)
                    except RetryableFetchError:
                        raise
                    except Exception as exc:
                        raise RetryableFetchError(
                            f"Playwright error fetching {url}: {exc}"
                        ) from exc
                    finally:
                        await page.close()

        raise RetryableFetchError(f"Exhausted Playwright retries fetching {url}")

    async def close(self) -> None:
        if self._context is not None:
            await self._context.close()
            self._context = None
        if self._browser is not None:
            await self._browser.close()
            self._browser = None
        if self._playwright is not None:
            await self._playwright.stop()
            self._playwright = None
