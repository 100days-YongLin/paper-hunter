"""Rate limiter for external API requests.

Implements per-API rate limiting using:
- asyncio.Semaphore for concurrency control
- Sliding window for per-second request rate limiting
- Minimum interval enforcement (for DBLP)

Supports configurable parameters via RateLimitConfig (Requirement 7.4).

Requirements: 7.1 (DBLP interval), 7.2 (Unpaywall limits),
              7.3 (Semantic Scholar limits), 7.4 (configurable),
              7.5 (PDF concurrency)
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from typing import Dict, Optional

from backend.config import RateLimitConfig


class _ApiLimiter:
    """Rate limiter for a single API endpoint.

    Combines:
    - A semaphore for max concurrency (if configured)
    - A sliding window for max requests per second (if configured)
    - A minimum interval between consecutive requests (if configured)
    """

    def __init__(
        self,
        *,
        max_concurrent: Optional[int] = None,
        max_per_second: Optional[int] = None,
        min_interval_seconds: Optional[float] = None,
    ) -> None:
        self._semaphore: Optional[asyncio.Semaphore] = None
        if max_concurrent is not None:
            self._semaphore = asyncio.Semaphore(max_concurrent)

        self._max_per_second = max_per_second
        self._request_timestamps: deque[float] = deque()

        self._min_interval = min_interval_seconds
        self._last_request_time: float = 0.0

        # Lock to serialize timing checks so concurrent callers
        # don't all pass the window check simultaneously.
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        """Acquire permission to make a request, waiting if necessary."""
        # 1. Acquire semaphore (concurrency limit)
        if self._semaphore is not None:
            await self._semaphore.acquire()

        # 2. Enforce timing constraints under a lock
        async with self._lock:
            now = time.monotonic()

            # 2a. Enforce minimum interval between requests
            if self._min_interval is not None and self._last_request_time > 0:
                elapsed = now - self._last_request_time
                if elapsed < self._min_interval:
                    wait_time = self._min_interval - elapsed
                    await asyncio.sleep(wait_time)
                    now = time.monotonic()

            # 2b. Enforce sliding window (max requests per second)
            if self._max_per_second is not None:
                # Remove timestamps older than 1 second
                window_start = now - 1.0
                while self._request_timestamps and self._request_timestamps[0] <= window_start:
                    self._request_timestamps.popleft()

                # If window is full, wait until the oldest request expires
                if len(self._request_timestamps) >= self._max_per_second:
                    oldest = self._request_timestamps[0]
                    wait_time = oldest + 1.0 - now
                    if wait_time > 0:
                        await asyncio.sleep(wait_time)
                        now = time.monotonic()
                        # Clean up again after sleeping
                        window_start = now - 1.0
                        while self._request_timestamps and self._request_timestamps[0] <= window_start:
                            self._request_timestamps.popleft()

                self._request_timestamps.append(now)

            self._last_request_time = now

    def release(self) -> None:
        """Release the concurrency semaphore (if applicable)."""
        if self._semaphore is not None:
            self._semaphore.release()


# Supported API names
DBLP = "dblp"
UNPAYWALL = "unpaywall"
SEMANTIC_SCHOLAR = "semantic_scholar"
PDF_DOWNLOAD = "pdf_download"


class RateLimiter:
    """Centralized rate limiter for all external API calls.

    Usage::

        limiter = RateLimiter(config)
        await limiter.acquire("dblp")
        try:
            response = await http_client.get(...)
        finally:
            limiter.release("dblp")

    Supported API names: "dblp", "unpaywall", "semantic_scholar", "pdf_download".
    """

    # Set of recognized API names for validation
    SUPPORTED_APIS = {DBLP, UNPAYWALL, SEMANTIC_SCHOLAR, PDF_DOWNLOAD}

    def __init__(self, config: RateLimitConfig) -> None:
        """Initialize rate limiters for each API based on config.

        Args:
            config: Rate limit configuration with per-API parameters.
        """
        self._config = config
        self._limiters: Dict[str, _ApiLimiter] = {
            DBLP: _ApiLimiter(
                min_interval_seconds=config.dblp_interval_seconds,
            ),
            UNPAYWALL: _ApiLimiter(
                max_concurrent=config.unpaywall_max_concurrent,
                max_per_second=config.unpaywall_max_per_second,
            ),
            SEMANTIC_SCHOLAR: _ApiLimiter(
                max_concurrent=config.semantic_scholar_max_concurrent,
                max_per_second=config.semantic_scholar_max_per_second,
            ),
            PDF_DOWNLOAD: _ApiLimiter(
                max_concurrent=config.pdf_max_concurrent,
            ),
        }

    async def acquire(self, api_name: str) -> None:
        """Acquire permission to call the specified API, waiting if necessary.

        Args:
            api_name: One of "dblp", "unpaywall", "semantic_scholar", "pdf_download".

        Raises:
            ValueError: If api_name is not recognized.
        """
        limiter = self._limiters.get(api_name)
        if limiter is None:
            raise ValueError(
                f"Unknown API name: {api_name!r}. "
                f"Supported: {sorted(self.SUPPORTED_APIS)}"
            )
        await limiter.acquire()

    def release(self, api_name: str) -> None:
        """Release the concurrency permit for the specified API.

        Args:
            api_name: One of "dblp", "unpaywall", "semantic_scholar", "pdf_download".

        Raises:
            ValueError: If api_name is not recognized.
        """
        limiter = self._limiters.get(api_name)
        if limiter is None:
            raise ValueError(
                f"Unknown API name: {api_name!r}. "
                f"Supported: {sorted(self.SUPPORTED_APIS)}"
            )
        limiter.release()

    @property
    def config(self) -> RateLimitConfig:
        """Return the current rate limit configuration."""
        return self._config
