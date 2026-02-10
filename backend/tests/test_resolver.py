"""Tests for backend.resolver — UnpaywallResolver, SemanticScholarResolver, OAResolver.

Validates OA link resolution, fallback chain, and error handling
using mocked HTTP responses.

Requirements:
  5.1 (Unpaywall first), 5.2 (extract best_oa_location.url),
  5.3 (fallback to Semantic Scholar), 5.4 (extract openAccessPdf.url),
  5.5 (mark PAYWALL_LOCKED when both fail)
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import httpx
import pytest

from backend.resolver import (
    OAResolver,
    SemanticScholarResolver,
    UnpaywallResolver,
    _extract_semantic_scholar_url,
    _extract_unpaywall_url,
)


# ---------------------------------------------------------------------------
# Helpers — build mock HTTP responses
# ---------------------------------------------------------------------------


def _mock_response(
    data: dict | None = None,
    status_code: int = 200,
    url: str = "https://api.unpaywall.org/v2/10.1145/12345",
    content: bytes | None = None,
) -> httpx.Response:
    """Create a mock httpx.Response."""
    kwargs: dict = {
        "status_code": status_code,
        "request": httpx.Request("GET", url),
    }
    if data is not None:
        kwargs["json"] = data
    elif content is not None:
        kwargs["content"] = content
    else:
        kwargs["json"] = {}
    return httpx.Response(**kwargs)


def _unpaywall_response(
    oa_url: str | None = None,
    is_oa: bool = True,
) -> dict:
    """Build a realistic Unpaywall API response."""
    data: dict = {
        "doi": "10.1145/12345",
        "is_oa": is_oa,
        "title": "Test Paper",
        "doi_url": "https://doi.org/10.1145/12345",
        "updated": "2024-01-01T00:00:00",
    }
    if oa_url:
        data["best_oa_location"] = {
            "url": oa_url,
            "url_for_pdf": oa_url,
            "url_for_landing_page": "https://example.com/landing",
            "evidence": "oa repository",
            "license": "cc-by",
            "version": "publishedVersion",
            "host_type": "repository",
        }
    else:
        data["best_oa_location"] = None
    return data


def _semantic_scholar_response(
    pdf_url: str | None = None,
) -> dict:
    """Build a realistic Semantic Scholar API response."""
    data: dict = {
        "paperId": "abc123",
        "externalIds": {"DOI": "10.1145/12345"},
    }
    if pdf_url:
        data["openAccessPdf"] = {"url": pdf_url, "status": "GREEN"}
    else:
        data["openAccessPdf"] = None
    return data


# ===========================================================================
# Tests — _extract_unpaywall_url helper
# ===========================================================================


class TestExtractUnpaywallUrl:
    """Verify extraction of OA URL from Unpaywall response data."""

    def test_valid_oa_location(self):
        data = _unpaywall_response(oa_url="https://example.com/paper.pdf")
        assert _extract_unpaywall_url(data) == "https://example.com/paper.pdf"

    def test_no_oa_location_none(self):
        data = _unpaywall_response(oa_url=None)
        assert _extract_unpaywall_url(data) is None

    def test_missing_best_oa_location_key(self):
        data = {"doi": "10.1145/12345", "is_oa": False}
        assert _extract_unpaywall_url(data) is None

    def test_empty_url_string(self):
        data = {"best_oa_location": {"url": ""}}
        assert _extract_unpaywall_url(data) is None

    def test_whitespace_only_url(self):
        data = {"best_oa_location": {"url": "   "}}
        assert _extract_unpaywall_url(data) is None

    def test_url_with_whitespace_is_stripped(self):
        data = {"best_oa_location": {"url": "  https://example.com/paper.pdf  "}}
        assert _extract_unpaywall_url(data) == "https://example.com/paper.pdf"

    def test_best_oa_location_not_dict(self):
        data = {"best_oa_location": "not a dict"}
        assert _extract_unpaywall_url(data) is None

    def test_url_not_string(self):
        data = {"best_oa_location": {"url": 12345}}
        assert _extract_unpaywall_url(data) is None


# ===========================================================================
# Tests — _extract_semantic_scholar_url helper
# ===========================================================================


class TestExtractSemanticScholarUrl:
    """Verify extraction of OA PDF URL from Semantic Scholar response data."""

    def test_valid_open_access_pdf(self):
        data = _semantic_scholar_response(pdf_url="https://arxiv.org/pdf/2401.00001")
        assert _extract_semantic_scholar_url(data) == "https://arxiv.org/pdf/2401.00001"

    def test_no_open_access_pdf_none(self):
        data = _semantic_scholar_response(pdf_url=None)
        assert _extract_semantic_scholar_url(data) is None

    def test_missing_open_access_pdf_key(self):
        data = {"paperId": "abc123"}
        assert _extract_semantic_scholar_url(data) is None

    def test_empty_url_string(self):
        data = {"openAccessPdf": {"url": ""}}
        assert _extract_semantic_scholar_url(data) is None

    def test_whitespace_only_url(self):
        data = {"openAccessPdf": {"url": "   "}}
        assert _extract_semantic_scholar_url(data) is None

    def test_url_with_whitespace_is_stripped(self):
        data = {"openAccessPdf": {"url": "  https://arxiv.org/pdf/2401.00001  "}}
        assert _extract_semantic_scholar_url(data) == "https://arxiv.org/pdf/2401.00001"

    def test_open_access_pdf_not_dict(self):
        data = {"openAccessPdf": "not a dict"}
        assert _extract_semantic_scholar_url(data) is None

    def test_url_not_string(self):
        data = {"openAccessPdf": {"url": 12345}}
        assert _extract_semantic_scholar_url(data) is None


# ===========================================================================
# Tests — UnpaywallResolver
# ===========================================================================


class TestUnpaywallResolver:
    """Verify UnpaywallResolver HTTP interaction and URL extraction."""

    @pytest.mark.asyncio
    async def test_resolve_returns_url_on_success(self):
        """When Unpaywall returns a valid OA location, resolve returns the URL."""
        resp_data = _unpaywall_response(oa_url="https://example.com/paper.pdf")
        resolver = UnpaywallResolver(base_url="https://api.unpaywall.org/v2")

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(resp_data)
            result = await resolver.resolve("10.1145/12345", "test@example.com")

        assert result == "https://example.com/paper.pdf"

    @pytest.mark.asyncio
    async def test_resolve_returns_none_when_no_oa(self):
        """When Unpaywall has no OA location, resolve returns None."""
        resp_data = _unpaywall_response(oa_url=None)
        resolver = UnpaywallResolver(base_url="https://api.unpaywall.org/v2")

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(resp_data)
            result = await resolver.resolve("10.1145/12345", "test@example.com")

        assert result is None

    @pytest.mark.asyncio
    async def test_resolve_returns_none_on_404(self):
        """When Unpaywall returns 404, resolve returns None."""
        resolver = UnpaywallResolver(base_url="https://api.unpaywall.org/v2")

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(
                data={"error": "not found"},
                status_code=404,
            )
            result = await resolver.resolve("10.9999/nonexistent", "test@example.com")

        assert result is None

    @pytest.mark.asyncio
    async def test_resolve_returns_none_on_timeout(self):
        """When the request times out, resolve returns None."""
        resolver = UnpaywallResolver(base_url="https://api.unpaywall.org/v2")

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.side_effect = httpx.TimeoutException("Connection timed out")
            result = await resolver.resolve("10.1145/12345", "test@example.com")

        assert result is None

    @pytest.mark.asyncio
    async def test_resolve_returns_none_on_network_error(self):
        """When a network error occurs, resolve returns None."""
        resolver = UnpaywallResolver(base_url="https://api.unpaywall.org/v2")

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.side_effect = httpx.ConnectError("Connection refused")
            result = await resolver.resolve("10.1145/12345", "test@example.com")

        assert result is None

    @pytest.mark.asyncio
    async def test_resolve_returns_none_on_500(self):
        """When Unpaywall returns a server error, resolve returns None."""
        resolver = UnpaywallResolver(base_url="https://api.unpaywall.org/v2")

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(
                data=None,
                status_code=500,
                content=b"Internal Server Error",
            )
            result = await resolver.resolve("10.1145/12345", "test@example.com")

        assert result is None

    @pytest.mark.asyncio
    async def test_resolve_passes_email_as_param(self):
        """The email should be passed as a query parameter."""
        resp_data = _unpaywall_response(oa_url=None)
        resolver = UnpaywallResolver(base_url="https://api.unpaywall.org/v2")

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(resp_data)
            await resolver.resolve("10.1145/12345", "user@university.edu")

        call_kwargs = mock_get.call_args
        # Check that email is in the params
        params = call_kwargs.kwargs.get("params") or call_kwargs[1].get("params", {})
        assert params.get("email") == "user@university.edu"

    @pytest.mark.asyncio
    async def test_resolve_constructs_correct_url(self):
        """The DOI should be appended to the base URL path."""
        resp_data = _unpaywall_response(oa_url=None)
        resolver = UnpaywallResolver(base_url="https://api.unpaywall.org/v2")

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(resp_data)
            await resolver.resolve("10.1145/12345", "test@example.com")

        call_args = mock_get.call_args
        called_url = call_args[0][0] if call_args[0] else call_args.kwargs.get("url", "")
        assert "10.1145/12345" in called_url


# ===========================================================================
# Tests — SemanticScholarResolver
# ===========================================================================


class TestSemanticScholarResolver:
    """Verify SemanticScholarResolver HTTP interaction and URL extraction."""

    @pytest.mark.asyncio
    async def test_resolve_returns_url_on_success(self):
        """When Semantic Scholar returns a valid OA PDF, resolve returns the URL."""
        resp_data = _semantic_scholar_response(
            pdf_url="https://arxiv.org/pdf/2401.00001"
        )
        resolver = SemanticScholarResolver(
            base_url="https://api.semanticscholar.org/graph/v1"
        )

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(
                resp_data,
                url="https://api.semanticscholar.org/graph/v1/paper/DOI:10.1145/12345",
            )
            result = await resolver.resolve("10.1145/12345")

        assert result == "https://arxiv.org/pdf/2401.00001"

    @pytest.mark.asyncio
    async def test_resolve_returns_none_when_no_pdf(self):
        """When Semantic Scholar has no OA PDF, resolve returns None."""
        resp_data = _semantic_scholar_response(pdf_url=None)
        resolver = SemanticScholarResolver(
            base_url="https://api.semanticscholar.org/graph/v1"
        )

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(
                resp_data,
                url="https://api.semanticscholar.org/graph/v1/paper/DOI:10.1145/12345",
            )
            result = await resolver.resolve("10.1145/12345")

        assert result is None

    @pytest.mark.asyncio
    async def test_resolve_returns_none_on_404(self):
        """When Semantic Scholar returns 404, resolve returns None."""
        resolver = SemanticScholarResolver(
            base_url="https://api.semanticscholar.org/graph/v1"
        )

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(
                data={"error": "Paper not found"},
                status_code=404,
                url="https://api.semanticscholar.org/graph/v1/paper/DOI:10.9999/none",
            )
            result = await resolver.resolve("10.9999/nonexistent")

        assert result is None

    @pytest.mark.asyncio
    async def test_resolve_returns_none_on_timeout(self):
        """When the request times out, resolve returns None."""
        resolver = SemanticScholarResolver(
            base_url="https://api.semanticscholar.org/graph/v1"
        )

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.side_effect = httpx.TimeoutException("Connection timed out")
            result = await resolver.resolve("10.1145/12345")

        assert result is None

    @pytest.mark.asyncio
    async def test_resolve_returns_none_on_network_error(self):
        """When a network error occurs, resolve returns None."""
        resolver = SemanticScholarResolver(
            base_url="https://api.semanticscholar.org/graph/v1"
        )

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.side_effect = httpx.ConnectError("Connection refused")
            result = await resolver.resolve("10.1145/12345")

        assert result is None

    @pytest.mark.asyncio
    async def test_resolve_passes_fields_param(self):
        """The fields=openAccessPdf parameter should be included."""
        resp_data = _semantic_scholar_response(pdf_url=None)
        resolver = SemanticScholarResolver(
            base_url="https://api.semanticscholar.org/graph/v1"
        )

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(
                resp_data,
                url="https://api.semanticscholar.org/graph/v1/paper/DOI:10.1145/12345",
            )
            await resolver.resolve("10.1145/12345")

        call_kwargs = mock_get.call_args
        params = call_kwargs.kwargs.get("params") or call_kwargs[1].get("params", {})
        assert params.get("fields") == "openAccessPdf"

    @pytest.mark.asyncio
    async def test_resolve_constructs_correct_url(self):
        """The URL should include DOI: prefix in the path."""
        resp_data = _semantic_scholar_response(pdf_url=None)
        resolver = SemanticScholarResolver(
            base_url="https://api.semanticscholar.org/graph/v1"
        )

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(
                resp_data,
                url="https://api.semanticscholar.org/graph/v1/paper/DOI:10.1145/12345",
            )
            await resolver.resolve("10.1145/12345")

        call_args = mock_get.call_args
        called_url = call_args[0][0] if call_args[0] else call_args.kwargs.get("url", "")
        assert "paper/DOI:10.1145/12345" in called_url


# ===========================================================================
# Tests — OAResolver (orchestration)
# ===========================================================================


class TestOAResolver:
    """Verify OAResolver fallback chain: Unpaywall → Semantic Scholar → PAYWALL_LOCKED."""

    @pytest.mark.asyncio
    async def test_unpaywall_success_returns_resolved(self):
        """When Unpaywall finds a link, return resolved with source=unpaywall."""
        unpaywall = AsyncMock()
        unpaywall.resolve = AsyncMock(return_value="https://example.com/paper.pdf")
        semantic_scholar = AsyncMock()
        semantic_scholar.resolve = AsyncMock(return_value=None)

        resolver = OAResolver(
            unpaywall=unpaywall,
            semantic_scholar=semantic_scholar,
            email="test@example.com",
        )
        result = await resolver.resolve("10.1145/12345")

        assert result.doi == "10.1145/12345"
        assert result.url == "https://example.com/paper.pdf"
        assert result.source == "unpaywall"
        assert result.status == "resolved"
        # Semantic Scholar should NOT be called when Unpaywall succeeds
        semantic_scholar.resolve.assert_not_called()

    @pytest.mark.asyncio
    async def test_fallback_to_semantic_scholar(self):
        """When Unpaywall fails, fall back to Semantic Scholar (Requirement 5.3)."""
        unpaywall = AsyncMock()
        unpaywall.resolve = AsyncMock(return_value=None)
        semantic_scholar = AsyncMock()
        semantic_scholar.resolve = AsyncMock(
            return_value="https://arxiv.org/pdf/2401.00001"
        )

        resolver = OAResolver(
            unpaywall=unpaywall,
            semantic_scholar=semantic_scholar,
            email="test@example.com",
        )
        result = await resolver.resolve("10.1145/12345")

        assert result.doi == "10.1145/12345"
        assert result.url == "https://arxiv.org/pdf/2401.00001"
        assert result.source == "semantic_scholar"
        assert result.status == "resolved"
        # Both should have been called
        unpaywall.resolve.assert_called_once()
        semantic_scholar.resolve.assert_called_once()

    @pytest.mark.asyncio
    async def test_paywall_locked_when_both_fail(self):
        """When both resolvers fail, return PAYWALL_LOCKED (Requirement 5.5)."""
        unpaywall = AsyncMock()
        unpaywall.resolve = AsyncMock(return_value=None)
        semantic_scholar = AsyncMock()
        semantic_scholar.resolve = AsyncMock(return_value=None)

        resolver = OAResolver(
            unpaywall=unpaywall,
            semantic_scholar=semantic_scholar,
            email="test@example.com",
        )
        result = await resolver.resolve("10.1145/12345")

        assert result.doi == "10.1145/12345"
        assert result.url is None
        assert result.source is None
        assert result.status == "paywall_locked"

    @pytest.mark.asyncio
    async def test_unpaywall_called_with_email(self):
        """OAResolver should pass the configured email to Unpaywall."""
        unpaywall = AsyncMock()
        unpaywall.resolve = AsyncMock(return_value="https://example.com/paper.pdf")
        semantic_scholar = AsyncMock()

        resolver = OAResolver(
            unpaywall=unpaywall,
            semantic_scholar=semantic_scholar,
            email="researcher@university.edu",
        )
        await resolver.resolve("10.1145/12345")

        unpaywall.resolve.assert_called_once_with(
            "10.1145/12345", "researcher@university.edu"
        )

    @pytest.mark.asyncio
    async def test_semantic_scholar_called_with_doi_only(self):
        """OAResolver should pass only the DOI to Semantic Scholar."""
        unpaywall = AsyncMock()
        unpaywall.resolve = AsyncMock(return_value=None)
        semantic_scholar = AsyncMock()
        semantic_scholar.resolve = AsyncMock(return_value=None)

        resolver = OAResolver(
            unpaywall=unpaywall,
            semantic_scholar=semantic_scholar,
            email="test@example.com",
        )
        await resolver.resolve("10.1145/12345")

        semantic_scholar.resolve.assert_called_once_with("10.1145/12345")

    @pytest.mark.asyncio
    async def test_result_is_resolve_result_type(self):
        """The return value should always be a ResolveResult instance."""
        from backend.models import ResolveResult

        unpaywall = AsyncMock()
        unpaywall.resolve = AsyncMock(return_value=None)
        semantic_scholar = AsyncMock()
        semantic_scholar.resolve = AsyncMock(return_value=None)

        resolver = OAResolver(
            unpaywall=unpaywall,
            semantic_scholar=semantic_scholar,
            email="test@example.com",
        )
        result = await resolver.resolve("10.1145/12345")

        assert isinstance(result, ResolveResult)

    @pytest.mark.asyncio
    async def test_doi_preserved_in_result(self):
        """The DOI in the result should match the input DOI."""
        unpaywall = AsyncMock()
        unpaywall.resolve = AsyncMock(return_value="https://example.com/paper.pdf")
        semantic_scholar = AsyncMock()

        resolver = OAResolver(
            unpaywall=unpaywall,
            semantic_scholar=semantic_scholar,
            email="test@example.com",
        )
        result = await resolver.resolve("10.1000/special-doi/123")

        assert result.doi == "10.1000/special-doi/123"


# ===========================================================================
# Tests — Integration-style (full HTTP mock)
# ===========================================================================


class TestOAResolverIntegration:
    """Integration-style tests with full HTTP mocking through the resolver chain."""

    @pytest.mark.asyncio
    async def test_full_chain_unpaywall_success(self):
        """Full chain: Unpaywall returns OA link → resolved."""
        unpaywall_data = _unpaywall_response(
            oa_url="https://repository.example.com/paper.pdf"
        )

        resolver = OAResolver(
            unpaywall=UnpaywallResolver(base_url="https://api.unpaywall.org/v2"),
            semantic_scholar=SemanticScholarResolver(
                base_url="https://api.semanticscholar.org/graph/v1"
            ),
            email="test@example.com",
        )

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(unpaywall_data)
            result = await resolver.resolve("10.1145/12345")

        assert result.status == "resolved"
        assert result.source == "unpaywall"
        assert result.url == "https://repository.example.com/paper.pdf"

    @pytest.mark.asyncio
    async def test_full_chain_fallback_to_semantic_scholar(self):
        """Full chain: Unpaywall has no OA → Semantic Scholar returns link → resolved."""
        unpaywall_data = _unpaywall_response(oa_url=None)
        ss_data = _semantic_scholar_response(
            pdf_url="https://arxiv.org/pdf/2401.00001"
        )

        resolver = OAResolver(
            unpaywall=UnpaywallResolver(base_url="https://api.unpaywall.org/v2"),
            semantic_scholar=SemanticScholarResolver(
                base_url="https://api.semanticscholar.org/graph/v1"
            ),
            email="test@example.com",
        )

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.side_effect = [
                _mock_response(unpaywall_data),
                _mock_response(
                    ss_data,
                    url="https://api.semanticscholar.org/graph/v1/paper/DOI:10.1145/12345",
                ),
            ]
            result = await resolver.resolve("10.1145/12345")

        assert result.status == "resolved"
        assert result.source == "semantic_scholar"
        assert result.url == "https://arxiv.org/pdf/2401.00001"

    @pytest.mark.asyncio
    async def test_full_chain_paywall_locked(self):
        """Full chain: both APIs have no OA → PAYWALL_LOCKED."""
        unpaywall_data = _unpaywall_response(oa_url=None)
        ss_data = _semantic_scholar_response(pdf_url=None)

        resolver = OAResolver(
            unpaywall=UnpaywallResolver(base_url="https://api.unpaywall.org/v2"),
            semantic_scholar=SemanticScholarResolver(
                base_url="https://api.semanticscholar.org/graph/v1"
            ),
            email="test@example.com",
        )

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.side_effect = [
                _mock_response(unpaywall_data),
                _mock_response(
                    ss_data,
                    url="https://api.semanticscholar.org/graph/v1/paper/DOI:10.1145/12345",
                ),
            ]
            result = await resolver.resolve("10.1145/12345")

        assert result.status == "paywall_locked"
        assert result.url is None
        assert result.source is None
