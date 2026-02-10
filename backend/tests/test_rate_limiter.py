"""Tests for backend.rate_limiter module.

Validates rate limiting behaviour for all supported APIs:
- DBLP: minimum 1s interval between requests (Requirement 7.1)
- Unpaywall: max 3 concurrent, max 10/s (Requirement 7.2)
- Semantic Scholar: max 1 concurrent, max 1/s (Requirement 7.3)
- PDF download: max 5 concurrent (Requirement 7.5)
- Configurable via RateLimitConfig (Requirement 7.4)
"""

from __future__ import annotations

import asyncio
import time

import pytest

from backend.config import RateLimitConfig
from backend.rate_limiter import (
    DBLP,
    PDF_DOWNLOAD,
    SEMANTIC_SCHOLAR,
    UNPAYWALL,
    RateLimiter,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _default_limiter() -> RateLimiter:
    """Create a RateLimiter with default config."""
    return RateLimiter(RateLimitConfig())


# ---------------------------------------------------------------------------
# Basic construction and validation
# ---------------------------------------------------------------------------

class TestRateLimiterConstruction:
    """RateLimiter initialisation and API name validation."""

    def test_creates_with_default_config(self):
        limiter = _default_limiter()
        assert limiter.config.dblp_interval_seconds == 1.0
        assert limiter.config.unpaywall_max_concurrent == 3
        assert limiter.config.pdf_max_concurrent == 5

    def test_creates_with_custom_config(self):
        cfg = RateLimitConfig(
            dblp_interval_seconds=2.0,
            unpaywall_max_concurrent=5,
            pdf_max_concurrent=10,
        )
        limiter = RateLimiter(cfg)
        assert limiter.config.dblp_interval_seconds == 2.0
        assert limiter.config.unpaywall_max_concurrent == 5
        assert limiter.config.pdf_max_concurrent == 10

    @pytest.mark.asyncio
    async def test_acquire_unknown_api_raises(self):
        limiter = _default_limiter()
        with pytest.raises(ValueError, match="Unknown API name"):
            await limiter.acquire("unknown_api")

    def test_release_unknown_api_raises(self):
        limiter = _default_limiter()
        with pytest.raises(ValueError, match="Unknown API name"):
            limiter.release("unknown_api")

    def test_supported_apis(self):
        assert RateLimiter.SUPPORTED_APIS == {"dblp", "unpaywall", "semantic_scholar", "pdf_download"}


# ---------------------------------------------------------------------------
# DBLP interval enforcement (Requirement 7.1)
# ---------------------------------------------------------------------------

class TestDblpInterval:
    """DBLP requests must have at least 1 second interval."""

    @pytest.mark.asyncio
    async def test_first_request_is_immediate(self):
        limiter = _default_limiter()
        start = time.monotonic()
        await limiter.acquire(DBLP)
        elapsed = time.monotonic() - start
        limiter.release(DBLP)
        # First request should be nearly instant
        assert elapsed < 0.1

    @pytest.mark.asyncio
    async def test_consecutive_requests_respect_interval(self):
        """Two consecutive DBLP requests should be at least 1s apart."""
        limiter = _default_limiter()

        await limiter.acquire(DBLP)
        t1 = time.monotonic()
        limiter.release(DBLP)

        await limiter.acquire(DBLP)
        t2 = time.monotonic()
        limiter.release(DBLP)

        interval = t2 - t1
        assert interval >= 0.95, f"DBLP interval was {interval:.3f}s, expected >= 1.0s"

    @pytest.mark.asyncio
    async def test_custom_dblp_interval(self):
        """Custom DBLP interval should be respected."""
        cfg = RateLimitConfig(dblp_interval_seconds=0.3)
        limiter = RateLimiter(cfg)

        await limiter.acquire(DBLP)
        t1 = time.monotonic()
        limiter.release(DBLP)

        await limiter.acquire(DBLP)
        t2 = time.monotonic()
        limiter.release(DBLP)

        interval = t2 - t1
        assert interval >= 0.25, f"Custom DBLP interval was {interval:.3f}s, expected >= 0.3s"


# ---------------------------------------------------------------------------
# Unpaywall concurrency and rate (Requirement 7.2)
# ---------------------------------------------------------------------------

class TestUnpaywallLimits:
    """Unpaywall: max 3 concurrent, max 10 per second."""

    @pytest.mark.asyncio
    async def test_concurrency_limit(self):
        """At most 3 Unpaywall requests should run concurrently."""
        limiter = _default_limiter()
        max_concurrent = 0
        current_concurrent = 0
        lock = asyncio.Lock()

        async def worker():
            nonlocal max_concurrent, current_concurrent
            await limiter.acquire(UNPAYWALL)
            try:
                async with lock:
                    current_concurrent += 1
                    if current_concurrent > max_concurrent:
                        max_concurrent = current_concurrent
                # Simulate some work
                await asyncio.sleep(0.05)
            finally:
                async with lock:
                    current_concurrent -= 1
                limiter.release(UNPAYWALL)

        # Launch 6 concurrent tasks (2x the limit)
        tasks = [asyncio.create_task(worker()) for _ in range(6)]
        await asyncio.gather(*tasks)

        assert max_concurrent <= 3, f"Max concurrent was {max_concurrent}, expected <= 3"

    @pytest.mark.asyncio
    async def test_acquire_and_release_cycle(self):
        """Basic acquire/release cycle should work without errors."""
        limiter = _default_limiter()
        await limiter.acquire(UNPAYWALL)
        limiter.release(UNPAYWALL)


# ---------------------------------------------------------------------------
# Semantic Scholar concurrency and rate (Requirement 7.3)
# ---------------------------------------------------------------------------

class TestSemanticScholarLimits:
    """Semantic Scholar: max 1 concurrent, max 1 per second."""

    @pytest.mark.asyncio
    async def test_concurrency_limit_one(self):
        """At most 1 Semantic Scholar request should run concurrently."""
        limiter = _default_limiter()
        max_concurrent = 0
        current_concurrent = 0
        lock = asyncio.Lock()

        async def worker():
            nonlocal max_concurrent, current_concurrent
            await limiter.acquire(SEMANTIC_SCHOLAR)
            try:
                async with lock:
                    current_concurrent += 1
                    if current_concurrent > max_concurrent:
                        max_concurrent = current_concurrent
                await asyncio.sleep(0.05)
            finally:
                async with lock:
                    current_concurrent -= 1
                limiter.release(SEMANTIC_SCHOLAR)

        tasks = [asyncio.create_task(worker()) for _ in range(3)]
        await asyncio.gather(*tasks)

        assert max_concurrent <= 1, f"Max concurrent was {max_concurrent}, expected <= 1"

    @pytest.mark.asyncio
    async def test_rate_limit_one_per_second(self):
        """Two consecutive Semantic Scholar requests should be at least 1s apart."""
        limiter = _default_limiter()

        await limiter.acquire(SEMANTIC_SCHOLAR)
        t1 = time.monotonic()
        limiter.release(SEMANTIC_SCHOLAR)

        await limiter.acquire(SEMANTIC_SCHOLAR)
        t2 = time.monotonic()
        limiter.release(SEMANTIC_SCHOLAR)

        interval = t2 - t1
        assert interval >= 0.95, f"Semantic Scholar interval was {interval:.3f}s, expected >= 1.0s"


# ---------------------------------------------------------------------------
# PDF download concurrency (Requirement 7.5)
# ---------------------------------------------------------------------------

class TestPdfDownloadLimits:
    """PDF downloads: max 5 concurrent."""

    @pytest.mark.asyncio
    async def test_concurrency_limit_five(self):
        """At most 5 PDF downloads should run concurrently."""
        limiter = _default_limiter()
        max_concurrent = 0
        current_concurrent = 0
        lock = asyncio.Lock()

        async def worker():
            nonlocal max_concurrent, current_concurrent
            await limiter.acquire(PDF_DOWNLOAD)
            try:
                async with lock:
                    current_concurrent += 1
                    if current_concurrent > max_concurrent:
                        max_concurrent = current_concurrent
                await asyncio.sleep(0.05)
            finally:
                async with lock:
                    current_concurrent -= 1
                limiter.release(PDF_DOWNLOAD)

        # Launch 10 concurrent tasks (2x the limit)
        tasks = [asyncio.create_task(worker()) for _ in range(10)]
        await asyncio.gather(*tasks)

        assert max_concurrent <= 5, f"Max concurrent was {max_concurrent}, expected <= 5"

    @pytest.mark.asyncio
    async def test_all_tasks_complete(self):
        """All PDF download tasks should eventually complete."""
        limiter = _default_limiter()
        completed = 0

        async def worker():
            nonlocal completed
            await limiter.acquire(PDF_DOWNLOAD)
            try:
                await asyncio.sleep(0.01)
                completed += 1
            finally:
                limiter.release(PDF_DOWNLOAD)

        tasks = [asyncio.create_task(worker()) for _ in range(10)]
        await asyncio.gather(*tasks)

        assert completed == 10


# ---------------------------------------------------------------------------
# Configurable parameters (Requirement 7.4)
# ---------------------------------------------------------------------------

class TestConfigurableParameters:
    """Rate limit parameters should be configurable via RateLimitConfig."""

    @pytest.mark.asyncio
    async def test_custom_pdf_concurrency(self):
        """Custom PDF concurrency limit should be respected."""
        cfg = RateLimitConfig(pdf_max_concurrent=2)
        limiter = RateLimiter(cfg)
        max_concurrent = 0
        current_concurrent = 0
        lock = asyncio.Lock()

        async def worker():
            nonlocal max_concurrent, current_concurrent
            await limiter.acquire(PDF_DOWNLOAD)
            try:
                async with lock:
                    current_concurrent += 1
                    if current_concurrent > max_concurrent:
                        max_concurrent = current_concurrent
                await asyncio.sleep(0.05)
            finally:
                async with lock:
                    current_concurrent -= 1
                limiter.release(PDF_DOWNLOAD)

        tasks = [asyncio.create_task(worker()) for _ in range(6)]
        await asyncio.gather(*tasks)

        assert max_concurrent <= 2, f"Max concurrent was {max_concurrent}, expected <= 2"

    @pytest.mark.asyncio
    async def test_custom_unpaywall_concurrency(self):
        """Custom Unpaywall concurrency limit should be respected."""
        cfg = RateLimitConfig(unpaywall_max_concurrent=1)
        limiter = RateLimiter(cfg)
        max_concurrent = 0
        current_concurrent = 0
        lock = asyncio.Lock()

        async def worker():
            nonlocal max_concurrent, current_concurrent
            await limiter.acquire(UNPAYWALL)
            try:
                async with lock:
                    current_concurrent += 1
                    if current_concurrent > max_concurrent:
                        max_concurrent = current_concurrent
                await asyncio.sleep(0.05)
            finally:
                async with lock:
                    current_concurrent -= 1
                limiter.release(UNPAYWALL)

        tasks = [asyncio.create_task(worker()) for _ in range(4)]
        await asyncio.gather(*tasks)

        assert max_concurrent <= 1, f"Max concurrent was {max_concurrent}, expected <= 1"

    def test_config_property_accessible(self):
        """The config property should return the original configuration."""
        cfg = RateLimitConfig(dblp_interval_seconds=3.0)
        limiter = RateLimiter(cfg)
        assert limiter.config is cfg
        assert limiter.config.dblp_interval_seconds == 3.0
