"""Tests for backend.fetcher — DblpFetcher and CrossrefFetcher.

Validates DBLP and Crossref API response parsing, error handling, and pagination
using mocked HTTP responses.

Requirements:
  1.1 (fetch conference papers), 1.3 (DBLP error handling)
  1.2 (fetch journal papers via Crossref), 1.4 (Crossref error handling)
  8.2 (incremental updates via from-update-date)
"""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from backend.fetcher import (
    CrossrefFetchError,
    CrossrefFetcher,
    DblpFetchError,
    DblpFetcher,
    PaperFilter,
    _extract_authors,
    _extract_crossref_authors,
    _extract_crossref_year,
)


# ---------------------------------------------------------------------------
# Helpers — build realistic DBLP JSON responses
# ---------------------------------------------------------------------------

def _make_hit(
    doi: str = "10.1145/12345",
    title: str = "Test Paper",
    authors: list[dict] | dict | None = None,
    year: str = "2024",
    venue: str = "CHI",
) -> dict:
    """Build a single DBLP hit dict."""
    if authors is None:
        authors = [{"@pid": "1/1", "text": "Alice"}]
    return {
        "@score": "1",
        "@id": "999",
        "info": {
            "authors": {"author": authors},
            "title": title,
            "venue": venue,
            "year": year,
            "type": "Conference and Workshop Papers",
            "key": "conf/chi/Test24",
            "doi": doi,
            "ee": f"https://doi.org/{doi}",
            "url": "https://dblp.org/rec/conf/chi/Test24",
        },
        "url": "URL#999",
    }


def _make_response(
    hits: list[dict],
    total: int | None = None,
    first: int = 0,
) -> dict:
    """Build a complete DBLP API JSON response."""
    if total is None:
        total = len(hits)
    return {
        "result": {
            "query": "test",
            "status": {"@code": "200", "text": "OK"},
            "time": {"@unit": "msecs", "text": "1.0"},
            "completions": {"@total": "0", "@computed": "0", "@sent": "0"},
            "hits": {
                "@total": str(total),
                "@computed": str(len(hits)),
                "@sent": str(len(hits)),
                "@first": str(first),
                "hit": hits,
            },
        }
    }


def _make_empty_response() -> dict:
    """Build a DBLP response with zero hits."""
    return {
        "result": {
            "query": "test",
            "status": {"@code": "200", "text": "OK"},
            "time": {"@unit": "msecs", "text": "0.5"},
            "completions": {"@total": "0", "@computed": "0", "@sent": "0"},
            "hits": {
                "@total": "0",
                "@computed": "0",
                "@sent": "0",
                "@first": "0",
            },
        }
    }


def _mock_response(data: dict, status_code: int = 200) -> httpx.Response:
    """Create a mock httpx.Response with JSON body."""
    return httpx.Response(
        status_code=status_code,
        json=data,
        request=httpx.Request("GET", "https://dblp.org/search/publ/api"),
    )


# ---------------------------------------------------------------------------
# Tests — Parsing
# ---------------------------------------------------------------------------

class TestDblpFetcherParsing:
    """Verify correct parsing of DBLP API responses."""

    @pytest.mark.asyncio
    async def test_parse_single_paper(self):
        """A response with one paper should yield one PaperMetadata."""
        hit = _make_hit(
            doi="10.1145/99999",
            title="My Paper",
            authors=[
                {"@pid": "1/1", "text": "Alice"},
                {"@pid": "2/2", "text": "Bob"},
            ],
            year="2024",
            venue="CHI",
        )
        resp_data = _make_response([hit])

        fetcher = DblpFetcher(base_url="https://dblp.org/search/publ/api")

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(resp_data)
            papers = await fetcher.fetch_conference("conf/chi/chi2024")

        assert len(papers) == 1
        p = papers[0]
        assert p.doi == "10.1145/99999"
        assert p.title == "My Paper"
        assert p.authors == ["Alice", "Bob"]
        assert p.year == 2024
        assert p.venue == "CHI"
        assert p.source == "dblp"

    @pytest.mark.asyncio
    async def test_parse_single_author_as_dict(self):
        """DBLP returns a dict (not list) when there is exactly one author."""
        hit = _make_hit(
            doi="10.1145/11111",
            authors={"@pid": "1/1", "text": "Solo Author"},
        )
        resp_data = _make_response([hit])

        fetcher = DblpFetcher()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(resp_data)
            papers = await fetcher.fetch_conference("conf/chi/chi2024")

        assert len(papers) == 1
        assert papers[0].authors == ["Solo Author"]

    @pytest.mark.asyncio
    async def test_skip_papers_without_doi(self):
        """Papers missing a DOI should be silently skipped."""
        hit_with_doi = _make_hit(doi="10.1145/12345")
        hit_no_doi = _make_hit()
        # Remove DOI from the second hit
        del hit_no_doi["info"]["doi"]

        resp_data = _make_response([hit_with_doi, hit_no_doi], total=2)

        fetcher = DblpFetcher()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(resp_data)
            papers = await fetcher.fetch_conference("conf/chi/chi2024")

        assert len(papers) == 1
        assert papers[0].doi == "10.1145/12345"

    @pytest.mark.asyncio
    async def test_empty_response(self):
        """An empty DBLP response should return an empty list."""
        resp_data = _make_empty_response()

        fetcher = DblpFetcher()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(resp_data)
            papers = await fetcher.fetch_conference("conf/chi/chi2024")

        assert papers == []

    @pytest.mark.asyncio
    async def test_multiple_papers(self):
        """Multiple papers should all be parsed correctly."""
        hits = [
            _make_hit(doi=f"10.1145/{i}", title=f"Paper {i}", year=str(2020 + i))
            for i in range(5)
        ]
        resp_data = _make_response(hits)

        fetcher = DblpFetcher()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(resp_data)
            papers = await fetcher.fetch_conference("conf/chi/chi2024")

        assert len(papers) == 5
        assert [p.doi for p in papers] == [f"10.1145/{i}" for i in range(5)]

    @pytest.mark.asyncio
    async def test_year_parsing_invalid_defaults_to_zero(self):
        """An invalid year string should default to 0."""
        hit = _make_hit(doi="10.1145/00000", year="unknown")
        resp_data = _make_response([hit])

        fetcher = DblpFetcher()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(resp_data)
            papers = await fetcher.fetch_conference("conf/chi/chi2024")

        assert papers[0].year == 0

    @pytest.mark.asyncio
    async def test_empty_authors(self):
        """A paper with no authors section should have an empty authors list."""
        hit = _make_hit(doi="10.1145/00001")
        # Remove authors entirely
        del hit["info"]["authors"]
        resp_data = _make_response([hit])

        fetcher = DblpFetcher()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(resp_data)
            papers = await fetcher.fetch_conference("conf/chi/chi2024")

        assert papers[0].authors == []


# ---------------------------------------------------------------------------
# Tests — _build_query (venue_key format handling)
# ---------------------------------------------------------------------------

class TestDblpBuildQuery:
    """Verify _build_query routes venue_key formats to the correct DBLP query."""

    def test_full_path_uses_toc_query(self):
        """A full proceeding path (≥2 slashes) should use toc:db/...bht: format."""
        query = DblpFetcher._build_query("conf/chi/chi2024")
        assert query == "toc:db/conf/chi/chi2024.bht:"

    def test_full_path_uist(self):
        """Another full path example."""
        query = DblpFetcher._build_query("conf/uist/uist2024")
        assert query == "toc:db/conf/uist/uist2024.bht:"

    def test_short_name_uses_stream_query(self):
        """A short name (no slashes) should use stream:streams/conf/....: format."""
        query = DblpFetcher._build_query("chi")
        assert query == "stream:streams/conf/chi:"

    def test_short_name_uist(self):
        query = DblpFetcher._build_query("uist")
        assert query == "stream:streams/conf/uist:"

    def test_short_name_cscw(self):
        query = DblpFetcher._build_query("cscw")
        assert query == "stream:streams/conf/cscw:"

    def test_category_plus_short_name_uses_stream_query(self):
        """A category/short-name (1 slash) should use stream:streams/....: format."""
        query = DblpFetcher._build_query("conf/chi")
        assert query == "stream:streams/conf/chi:"

    def test_category_plus_short_name_journals(self):
        """Journal category should also work with stream: query."""
        query = DblpFetcher._build_query("journals/tochi")
        assert query == "stream:streams/journals/tochi:"

    def test_strips_leading_trailing_slashes(self):
        """Leading/trailing slashes should be stripped before processing."""
        query = DblpFetcher._build_query("/conf/chi/chi2024/")
        assert query == "toc:db/conf/chi/chi2024.bht:"

    def test_strips_leading_slash_short_name(self):
        query = DblpFetcher._build_query("/chi/")
        assert query == "stream:streams/conf/chi:"


class TestDblpFetcherShortVenueKey:
    """Verify that fetch_conference works with short venue_key values."""

    @pytest.mark.asyncio
    async def test_short_name_sends_stream_query(self):
        """A short venue_key like 'chi' should produce a stream: query."""
        hit = _make_hit(doi="10.1145/short1", title="Short Name Paper")
        resp_data = _make_response([hit])

        fetcher = DblpFetcher()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(resp_data)
            papers = await fetcher.fetch_conference("chi")

        assert len(papers) == 1
        assert papers[0].doi == "10.1145/short1"

        # Verify the query parameter used stream: format
        call_kwargs = mock_get.call_args
        params = call_kwargs.kwargs.get("params") or call_kwargs[1].get("params", {})
        assert params["q"] == "stream:streams/conf/chi:"

    @pytest.mark.asyncio
    async def test_category_short_name_sends_stream_query(self):
        """A venue_key like 'conf/chi' should produce a stream: query."""
        hit = _make_hit(doi="10.1145/cat1", title="Category Paper")
        resp_data = _make_response([hit])

        fetcher = DblpFetcher()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(resp_data)
            papers = await fetcher.fetch_conference("conf/chi")

        assert len(papers) == 1

        call_kwargs = mock_get.call_args
        params = call_kwargs.kwargs.get("params") or call_kwargs[1].get("params", {})
        assert params["q"] == "stream:streams/conf/chi:"

    @pytest.mark.asyncio
    async def test_full_path_sends_toc_query(self):
        """A full path venue_key should still use the toc: query."""
        hit = _make_hit(doi="10.1145/full1", title="Full Path Paper")
        resp_data = _make_response([hit])

        fetcher = DblpFetcher()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(resp_data)
            papers = await fetcher.fetch_conference("conf/chi/chi2024")

        assert len(papers) == 1

        call_kwargs = mock_get.call_args
        params = call_kwargs.kwargs.get("params") or call_kwargs[1].get("params", {})
        assert params["q"] == "toc:db/conf/chi/chi2024.bht:"


# ---------------------------------------------------------------------------
# Tests — Pagination
# ---------------------------------------------------------------------------

class TestDblpFetcherPagination:
    """Verify pagination across multiple API requests."""

    @pytest.mark.asyncio
    async def test_pagination_two_pages(self):
        """When total > page size, fetcher should request multiple pages."""
        page1_hits = [_make_hit(doi=f"10.1145/{i}") for i in range(3)]
        page2_hits = [_make_hit(doi=f"10.1145/{i}") for i in range(3, 5)]

        page1_resp = _make_response(page1_hits, total=5, first=0)
        page2_resp = _make_response(page2_hits, total=5, first=3)

        fetcher = DblpFetcher()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.side_effect = [
                _mock_response(page1_resp),
                _mock_response(page2_resp),
            ]
            papers = await fetcher.fetch_conference("conf/chi/chi2024")

        assert len(papers) == 5
        assert mock_get.call_count == 2


# ---------------------------------------------------------------------------
# Tests — Error Handling (Requirement 1.3)
# ---------------------------------------------------------------------------

class TestDblpFetcherErrors:
    """Verify error handling for API failures and timeouts."""

    @pytest.mark.asyncio
    async def test_timeout_raises_fetch_error(self):
        """A timeout should raise DblpFetchError with descriptive message."""
        fetcher = DblpFetcher()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.side_effect = httpx.TimeoutException("Connection timed out")
            with pytest.raises(DblpFetchError, match="timeout"):
                await fetcher.fetch_conference("conf/chi/chi2024")

    @pytest.mark.asyncio
    async def test_http_500_raises_fetch_error(self):
        """A 500 response should raise DblpFetchError."""
        fetcher = DblpFetcher()

        error_response = httpx.Response(
            status_code=500,
            request=httpx.Request("GET", "https://dblp.org/search/publ/api"),
        )

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = error_response
            with pytest.raises(DblpFetchError, match="server error|HTTP error"):
                await fetcher.fetch_conference("conf/chi/chi2024")

    @pytest.mark.asyncio
    async def test_network_error_raises_fetch_error(self):
        """A network-level error should raise DblpFetchError."""
        fetcher = DblpFetcher()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.side_effect = httpx.ConnectError("Connection refused")
            with pytest.raises(DblpFetchError, match="request failed"):
                await fetcher.fetch_conference("conf/chi/chi2024")

    @pytest.mark.asyncio
    async def test_invalid_json_raises_fetch_error(self):
        """Non-JSON response body should raise DblpFetchError."""
        fetcher = DblpFetcher()

        bad_response = httpx.Response(
            status_code=200,
            content=b"<html>not json</html>",
            request=httpx.Request("GET", "https://dblp.org/search/publ/api"),
            headers={"content-type": "text/html"},
        )

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = bad_response
            with pytest.raises(DblpFetchError, match="invalid JSON"):
                await fetcher.fetch_conference("conf/chi/chi2024")

    @pytest.mark.asyncio
    async def test_unexpected_structure_raises_fetch_error(self):
        """A response missing expected keys should raise DblpFetchError."""
        fetcher = DblpFetcher()

        bad_data = {"unexpected": "structure"}

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(bad_data)
            with pytest.raises(DblpFetchError, match="Unexpected"):
                await fetcher.fetch_conference("conf/chi/chi2024")


# ---------------------------------------------------------------------------
# Tests — _extract_authors helper
# ---------------------------------------------------------------------------

class TestExtractAuthors:
    """Verify the _extract_authors helper handles all DBLP author formats."""

    def test_list_of_dicts(self):
        info = {"authors": {"author": [
            {"@pid": "1/1", "text": "Alice"},
            {"@pid": "2/2", "text": "Bob"},
        ]}}
        assert _extract_authors(info) == ["Alice", "Bob"]

    def test_single_dict(self):
        info = {"authors": {"author": {"@pid": "1/1", "text": "Solo"}}}
        assert _extract_authors(info) == ["Solo"]

    def test_no_authors_key(self):
        info = {}
        assert _extract_authors(info) == []

    def test_empty_author_list(self):
        info = {"authors": {"author": []}}
        assert _extract_authors(info) == []

    def test_author_as_string(self):
        """Edge case: author entry is a plain string."""
        info = {"authors": {"author": [
            "Plain String Author",
        ]}}
        assert _extract_authors(info) == ["Plain String Author"]

    def test_skips_empty_names(self):
        info = {"authors": {"author": [
            {"@pid": "1/1", "text": ""},
            {"@pid": "2/2", "text": "Valid"},
        ]}}
        assert _extract_authors(info) == ["Valid"]


# ===========================================================================
# Crossref Fetcher Tests (Requirements 1.2, 1.4, 8.2)
# ===========================================================================

# ---------------------------------------------------------------------------
# Helpers — build realistic Crossref JSON responses
# ---------------------------------------------------------------------------

def _make_crossref_item(
    doi: str = "10.1000/test.123",
    title: str = "Test Journal Paper",
    authors: list[dict] | None = None,
    year: int = 2024,
    venue: str = "Journal of Testing",
    abstract: str | None = None,
) -> dict:
    """Build a single Crossref work item dict."""
    if authors is None:
        authors = [{"given": "Alice", "family": "Smith"}]
    item = {
        "DOI": doi,
        "title": [title],
        "author": authors,
        "container-title": [venue],
        "issued": {"date-parts": [[year, 1, 15]]},
        "type": "journal-article",
    }
    if abstract is not None:
        item["abstract"] = abstract
    return item


def _make_crossref_response(
    items: list[dict],
    next_cursor: str | None = None,
) -> dict:
    """Build a complete Crossref API JSON response."""
    message: dict = {
        "items": items,
        "total-results": len(items),
        "items-per-page": 100,
    }
    if next_cursor is not None:
        message["next-cursor"] = next_cursor
    return {
        "status": "ok",
        "message-type": "work-list",
        "message-version": "1.0.0",
        "message": message,
    }


def _mock_crossref_response(data: dict, status_code: int = 200) -> httpx.Response:
    """Create a mock httpx.Response with JSON body for Crossref."""
    return httpx.Response(
        status_code=status_code,
        json=data,
        request=httpx.Request(
            "GET", "https://api.crossref.org/journals/0001-0782/works"
        ),
    )


# ---------------------------------------------------------------------------
# Tests — Crossref Parsing (Requirement 1.2)
# ---------------------------------------------------------------------------

class TestCrossrefFetcherParsing:
    """Verify correct parsing of Crossref API responses."""

    @pytest.mark.asyncio
    async def test_parse_single_paper(self):
        """A response with one paper should yield one PaperMetadata."""
        item = _make_crossref_item(
            doi="10.1000/journal.001",
            title="Deep Learning for HCI",
            authors=[
                {"given": "Alice", "family": "Smith"},
                {"given": "Bob", "family": "Jones"},
            ],
            year=2024,
            venue="Journal of HCI",
        )
        resp_data = _make_crossref_response([item])

        fetcher = CrossrefFetcher(base_url="https://api.crossref.org")

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_crossref_response(resp_data)
            papers = await fetcher.fetch_journal("0001-0782")

        assert len(papers) == 1
        p = papers[0]
        assert p.doi == "10.1000/journal.001"
        assert p.title == "Deep Learning for HCI"
        assert p.authors == ["Alice Smith", "Bob Jones"]
        assert p.year == 2024
        assert p.venue == "Journal of HCI"
        assert p.source == "crossref"

    @pytest.mark.asyncio
    async def test_parse_paper_with_abstract(self):
        """Papers with abstracts should have the abstract field populated."""
        item = _make_crossref_item(
            doi="10.1000/journal.002",
            abstract="<p>This paper explores...</p>",
        )
        resp_data = _make_crossref_response([item])

        fetcher = CrossrefFetcher()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_crossref_response(resp_data)
            papers = await fetcher.fetch_journal("0001-0782")

        assert papers[0].abstract == "<p>This paper explores...</p>"

    @pytest.mark.asyncio
    async def test_skip_items_without_doi(self):
        """Items missing a DOI should be silently skipped."""
        item_with_doi = _make_crossref_item(doi="10.1000/valid")
        item_no_doi = _make_crossref_item()
        del item_no_doi["DOI"]

        resp_data = _make_crossref_response([item_with_doi, item_no_doi])

        fetcher = CrossrefFetcher()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_crossref_response(resp_data)
            papers = await fetcher.fetch_journal("0001-0782")

        assert len(papers) == 1
        assert papers[0].doi == "10.1000/valid"

    @pytest.mark.asyncio
    async def test_empty_response(self):
        """An empty Crossref response should return an empty list."""
        resp_data = _make_crossref_response([])

        fetcher = CrossrefFetcher()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_crossref_response(resp_data)
            papers = await fetcher.fetch_journal("0001-0782")

        assert papers == []

    @pytest.mark.asyncio
    async def test_multiple_papers(self):
        """Multiple papers should all be parsed correctly."""
        items = [
            _make_crossref_item(
                doi=f"10.1000/paper.{i}",
                title=f"Paper {i}",
                year=2020 + i,
            )
            for i in range(5)
        ]
        resp_data = _make_crossref_response(items)

        fetcher = CrossrefFetcher()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_crossref_response(resp_data)
            papers = await fetcher.fetch_journal("0001-0782")

        assert len(papers) == 5
        assert [p.doi for p in papers] == [f"10.1000/paper.{i}" for i in range(5)]

    @pytest.mark.asyncio
    async def test_missing_title_defaults_to_empty(self):
        """A paper with no title should have an empty title string."""
        item = _make_crossref_item(doi="10.1000/notitle")
        item["title"] = []
        resp_data = _make_crossref_response([item])

        fetcher = CrossrefFetcher()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_crossref_response(resp_data)
            papers = await fetcher.fetch_journal("0001-0782")

        assert papers[0].title == ""

    @pytest.mark.asyncio
    async def test_missing_venue_defaults_to_empty(self):
        """A paper with no container-title should have an empty venue."""
        item = _make_crossref_item(doi="10.1000/novenue")
        item["container-title"] = []
        resp_data = _make_crossref_response([item])

        fetcher = CrossrefFetcher()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_crossref_response(resp_data)
            papers = await fetcher.fetch_journal("0001-0782")

        assert papers[0].venue == ""

    @pytest.mark.asyncio
    async def test_no_authors_returns_empty_list(self):
        """A paper with no author field should have an empty authors list."""
        item = _make_crossref_item(doi="10.1000/noauthor")
        del item["author"]
        resp_data = _make_crossref_response([item])

        fetcher = CrossrefFetcher()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_crossref_response(resp_data)
            papers = await fetcher.fetch_journal("0001-0782")

        assert papers[0].authors == []


# ---------------------------------------------------------------------------
# Tests — Crossref Pagination
# ---------------------------------------------------------------------------

class TestCrossrefFetcherPagination:
    """Verify cursor-based pagination across multiple API requests."""

    @pytest.mark.asyncio
    async def test_pagination_two_pages(self):
        """When next-cursor is present, fetcher should request the next page."""
        page1_items = [
            _make_crossref_item(doi=f"10.1000/p{i}") for i in range(3)
        ]
        page2_items = [
            _make_crossref_item(doi=f"10.1000/p{i}") for i in range(3, 5)
        ]

        page1_resp = _make_crossref_response(page1_items, next_cursor="cursor_page2")
        page2_resp = _make_crossref_response(page2_items, next_cursor=None)

        fetcher = CrossrefFetcher()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.side_effect = [
                _mock_crossref_response(page1_resp),
                _mock_crossref_response(page2_resp),
            ]
            papers = await fetcher.fetch_journal("0001-0782")

        assert len(papers) == 5
        assert mock_get.call_count == 2

    @pytest.mark.asyncio
    async def test_pagination_stops_on_same_cursor(self):
        """Pagination should stop if the cursor doesn't change."""
        items = [_make_crossref_item(doi="10.1000/only")]
        # Crossref sometimes returns the same cursor when there are no more results
        resp_data = _make_crossref_response(items, next_cursor="*")

        fetcher = CrossrefFetcher()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_crossref_response(resp_data)
            papers = await fetcher.fetch_journal("0001-0782")

        assert len(papers) == 1
        # Should only call once since cursor "*" == initial cursor "*"
        assert mock_get.call_count == 1


# ---------------------------------------------------------------------------
# Tests — Crossref from-update-date (Requirement 8.2)
# ---------------------------------------------------------------------------

class TestCrossrefFetcherIncrementalUpdate:
    """Verify from-update-date parameter support for incremental updates."""

    @pytest.mark.asyncio
    async def test_from_update_date_passed_to_api(self):
        """The from-update-date filter should be included in the API request."""
        resp_data = _make_crossref_response([])

        fetcher = CrossrefFetcher()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_crossref_response(resp_data)
            await fetcher.fetch_journal("0001-0782", from_update_date="2024-01-01")

        # Verify the filter parameter was passed
        call_kwargs = mock_get.call_args
        params = call_kwargs.kwargs.get("params") or call_kwargs[1].get("params", {})
        assert "filter" in params
        assert params["filter"] == "from-update-date:2024-01-01"

    @pytest.mark.asyncio
    async def test_no_from_update_date_omits_filter(self):
        """When from_update_date is None, no filter parameter should be sent."""
        resp_data = _make_crossref_response([])

        fetcher = CrossrefFetcher()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_crossref_response(resp_data)
            await fetcher.fetch_journal("0001-0782")

        call_kwargs = mock_get.call_args
        params = call_kwargs.kwargs.get("params") or call_kwargs[1].get("params", {})
        assert "filter" not in params


# ---------------------------------------------------------------------------
# Tests — Crossref Error Handling (Requirement 1.4)
# ---------------------------------------------------------------------------

class TestCrossrefFetcherErrors:
    """Verify error handling for Crossref API failures and timeouts."""

    @pytest.mark.asyncio
    async def test_timeout_raises_fetch_error(self):
        """A timeout should raise CrossrefFetchError with descriptive message."""
        fetcher = CrossrefFetcher()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.side_effect = httpx.TimeoutException("Connection timed out")
            with pytest.raises(CrossrefFetchError, match="timeout"):
                await fetcher.fetch_journal("0001-0782")

    @pytest.mark.asyncio
    async def test_http_500_raises_fetch_error(self):
        """A 500 response should raise CrossrefFetchError."""
        fetcher = CrossrefFetcher()

        error_response = httpx.Response(
            status_code=500,
            request=httpx.Request(
                "GET", "https://api.crossref.org/journals/0001-0782/works"
            ),
        )

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = error_response
            with pytest.raises(CrossrefFetchError, match="HTTP error"):
                await fetcher.fetch_journal("0001-0782")

    @pytest.mark.asyncio
    async def test_http_404_raises_fetch_error(self):
        """A 404 response (invalid ISSN) should raise CrossrefFetchError."""
        fetcher = CrossrefFetcher()

        error_response = httpx.Response(
            status_code=404,
            request=httpx.Request(
                "GET", "https://api.crossref.org/journals/invalid/works"
            ),
        )

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = error_response
            with pytest.raises(CrossrefFetchError, match="HTTP error"):
                await fetcher.fetch_journal("invalid")

    @pytest.mark.asyncio
    async def test_network_error_raises_fetch_error(self):
        """A network-level error should raise CrossrefFetchError."""
        fetcher = CrossrefFetcher()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.side_effect = httpx.ConnectError("Connection refused")
            with pytest.raises(CrossrefFetchError, match="request failed"):
                await fetcher.fetch_journal("0001-0782")

    @pytest.mark.asyncio
    async def test_invalid_json_raises_fetch_error(self):
        """Non-JSON response body should raise CrossrefFetchError."""
        fetcher = CrossrefFetcher()

        bad_response = httpx.Response(
            status_code=200,
            content=b"<html>not json</html>",
            request=httpx.Request(
                "GET", "https://api.crossref.org/journals/0001-0782/works"
            ),
            headers={"content-type": "text/html"},
        )

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = bad_response
            with pytest.raises(CrossrefFetchError, match="invalid JSON"):
                await fetcher.fetch_journal("0001-0782")

    @pytest.mark.asyncio
    async def test_unexpected_structure_raises_fetch_error(self):
        """A response missing expected keys should raise CrossrefFetchError."""
        fetcher = CrossrefFetcher()

        bad_data = {"unexpected": "structure"}

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_crossref_response(bad_data)
            with pytest.raises(CrossrefFetchError, match="Unexpected"):
                await fetcher.fetch_journal("0001-0782")


# ---------------------------------------------------------------------------
# Tests — _extract_crossref_authors helper
# ---------------------------------------------------------------------------

class TestExtractCrossrefAuthors:
    """Verify the _extract_crossref_authors helper handles all Crossref author formats."""

    def test_given_and_family(self):
        authors = [
            {"given": "Alice", "family": "Smith"},
            {"given": "Bob", "family": "Jones"},
        ]
        assert _extract_crossref_authors(authors) == ["Alice Smith", "Bob Jones"]

    def test_family_only(self):
        authors = [{"family": "Consortium"}]
        assert _extract_crossref_authors(authors) == ["Consortium"]

    def test_given_only(self):
        authors = [{"given": "Madonna"}]
        assert _extract_crossref_authors(authors) == ["Madonna"]

    def test_organizational_author(self):
        authors = [{"name": "WHO Research Group"}]
        assert _extract_crossref_authors(authors) == ["WHO Research Group"]

    def test_empty_list(self):
        assert _extract_crossref_authors([]) == []

    def test_mixed_formats(self):
        authors = [
            {"given": "Alice", "family": "Smith"},
            {"name": "Research Group"},
            {"family": "Solo"},
        ]
        assert _extract_crossref_authors(authors) == [
            "Alice Smith",
            "Research Group",
            "Solo",
        ]


# ---------------------------------------------------------------------------
# Tests — _extract_crossref_year helper
# ---------------------------------------------------------------------------

class TestExtractCrossrefYear:
    """Verify the _extract_crossref_year helper handles various date formats."""

    def test_issued_date(self):
        item = {"issued": {"date-parts": [[2024, 3, 15]]}}
        assert _extract_crossref_year(item) == 2024

    def test_published_date_preferred(self):
        """published should be tried before issued."""
        item = {
            "published": {"date-parts": [[2023]]},
            "issued": {"date-parts": [[2024, 1, 1]]},
        }
        assert _extract_crossref_year(item) == 2023

    def test_created_date_fallback(self):
        """created should be used when published and issued are missing."""
        item = {"created": {"date-parts": [[2022, 6]]}}
        assert _extract_crossref_year(item) == 2022

    def test_no_date_returns_zero(self):
        item = {}
        assert _extract_crossref_year(item) == 0

    def test_empty_date_parts_returns_zero(self):
        item = {"issued": {"date-parts": [[]]}}
        assert _extract_crossref_year(item) == 0

    def test_year_only_date_parts(self):
        item = {"issued": {"date-parts": [[2021]]}}
        assert _extract_crossref_year(item) == 2021


# ===========================================================================
# PaperFilter Tests (Requirements 2.1–2.5)
# ===========================================================================

from pathlib import Path
from backend.models import PaperMetadata
from backend.storage import DedupStore


def _make_paper(
    doi: str = "10.1145/test",
    title: str = "Test Paper",
    authors: list[str] | None = None,
    year: int = 2024,
    venue: str = "CHI",
    source: str = "dblp",
) -> PaperMetadata:
    """Helper to create a PaperMetadata instance for testing."""
    return PaperMetadata(
        doi=doi,
        title=title,
        authors=authors or ["Author"],
        year=year,
        venue=venue,
        source=source,
    )


# ---------------------------------------------------------------------------
# Tests — Keyword Filtering (Requirements 2.1, 2.5)
# ---------------------------------------------------------------------------


class TestPaperFilterKeywords:
    """Verify keyword-based title filtering."""

    def test_filter_matches_keyword_in_title(self):
        """Papers whose title contains a keyword should be retained."""
        papers = [
            _make_paper(doi="10.1/a", title="Deep Learning for HCI"),
            _make_paper(doi="10.1/b", title="Survey of Databases"),
            _make_paper(doi="10.1/c", title="Machine Learning Advances"),
        ]
        pf = PaperFilter()
        result = pf.filter_by_keywords(papers, ["learning"])
        assert len(result) == 2
        assert {p.doi for p in result} == {"10.1/a", "10.1/c"}

    def test_filter_case_insensitive(self):
        """Keyword matching should be case-insensitive (Requirement 2.1)."""
        papers = [
            _make_paper(doi="10.1/a", title="DEEP LEARNING FOR HCI"),
            _make_paper(doi="10.1/b", title="deep learning for hci"),
            _make_paper(doi="10.1/c", title="Deep Learning For HCI"),
        ]
        pf = PaperFilter()
        result = pf.filter_by_keywords(papers, ["Deep Learning"])
        assert len(result) == 3

    def test_filter_multiple_keywords_or_logic(self):
        """A paper matching ANY keyword should be retained."""
        papers = [
            _make_paper(doi="10.1/a", title="Deep Learning for HCI"),
            _make_paper(doi="10.1/b", title="User Interface Design"),
            _make_paper(doi="10.1/c", title="Database Systems"),
        ]
        pf = PaperFilter()
        result = pf.filter_by_keywords(papers, ["learning", "interface"])
        assert len(result) == 2
        assert {p.doi for p in result} == {"10.1/a", "10.1/b"}

    def test_empty_keywords_returns_all(self):
        """Empty keyword list should skip filtering (Requirement 2.5)."""
        papers = [
            _make_paper(doi="10.1/a", title="Paper A"),
            _make_paper(doi="10.1/b", title="Paper B"),
        ]
        pf = PaperFilter()
        result = pf.filter_by_keywords(papers, [])
        assert len(result) == 2

    def test_no_match_returns_empty(self):
        """When no paper matches any keyword, result should be empty."""
        papers = [
            _make_paper(doi="10.1/a", title="Paper about cats"),
            _make_paper(doi="10.1/b", title="Paper about dogs"),
        ]
        pf = PaperFilter()
        result = pf.filter_by_keywords(papers, ["quantum"])
        assert result == []

    def test_empty_papers_returns_empty(self):
        """Filtering an empty paper list should return an empty list."""
        pf = PaperFilter()
        result = pf.filter_by_keywords([], ["learning"])
        assert result == []

    def test_keyword_partial_match(self):
        """Keywords should match as substrings within the title."""
        papers = [
            _make_paper(doi="10.1/a", title="Reinforcement Learning"),
        ]
        pf = PaperFilter()
        result = pf.filter_by_keywords(papers, ["learn"])
        assert len(result) == 1


# ---------------------------------------------------------------------------
# Tests — Deduplication (Requirements 2.2, 2.3, 2.4)
# ---------------------------------------------------------------------------


class TestPaperFilterDeduplicate:
    """Verify DOI-based deduplication against DedupStore."""

    def test_new_papers_pass_through(self, tmp_path: Path):
        """Papers with DOIs not in the store should be returned."""
        store = DedupStore(tmp_path / "dedup.json")
        papers = [
            _make_paper(doi="10.1/new1"),
            _make_paper(doi="10.1/new2"),
        ]
        pf = PaperFilter()
        result = pf.deduplicate(papers, store)
        assert len(result) == 2

    def test_duplicate_papers_skipped(self, tmp_path: Path):
        """Papers whose DOI is already in the store should be skipped (Req 2.3)."""
        store = DedupStore(tmp_path / "dedup.json")
        store.add("10.1/existing")

        papers = [
            _make_paper(doi="10.1/existing"),
            _make_paper(doi="10.1/new"),
        ]
        pf = PaperFilter()
        result = pf.deduplicate(papers, store)
        assert len(result) == 1
        assert result[0].doi == "10.1/new"

    def test_new_dois_added_to_store(self, tmp_path: Path):
        """New paper DOIs should be added to the dedup store (Req 2.4)."""
        store = DedupStore(tmp_path / "dedup.json")
        papers = [
            _make_paper(doi="10.1/brand_new"),
        ]
        pf = PaperFilter()
        pf.deduplicate(papers, store)
        assert store.contains("10.1/brand_new")

    def test_all_duplicates_returns_empty(self, tmp_path: Path):
        """When all papers are duplicates, result should be empty."""
        store = DedupStore(tmp_path / "dedup.json")
        store.add("10.1/a")
        store.add("10.1/b")

        papers = [
            _make_paper(doi="10.1/a"),
            _make_paper(doi="10.1/b"),
        ]
        pf = PaperFilter()
        result = pf.deduplicate(papers, store)
        assert result == []

    def test_empty_papers_returns_empty(self, tmp_path: Path):
        """Deduplicating an empty list should return an empty list."""
        store = DedupStore(tmp_path / "dedup.json")
        pf = PaperFilter()
        result = pf.deduplicate([], store)
        assert result == []

    def test_mixed_new_and_duplicate(self, tmp_path: Path):
        """Mix of new and duplicate papers should only return new ones."""
        store = DedupStore(tmp_path / "dedup.json")
        store.add("10.1/old1")
        store.add("10.1/old2")

        papers = [
            _make_paper(doi="10.1/old1"),
            _make_paper(doi="10.1/new1"),
            _make_paper(doi="10.1/old2"),
            _make_paper(doi="10.1/new2"),
        ]
        pf = PaperFilter()
        result = pf.deduplicate(papers, store)
        assert len(result) == 2
        assert {p.doi for p in result} == {"10.1/new1", "10.1/new2"}

    def test_duplicate_dois_within_batch(self, tmp_path: Path):
        """If the same DOI appears twice in the input, only the first should pass."""
        store = DedupStore(tmp_path / "dedup.json")
        papers = [
            _make_paper(doi="10.1/dup", title="First"),
            _make_paper(doi="10.1/dup", title="Second"),
        ]
        pf = PaperFilter()
        result = pf.deduplicate(papers, store)
        # First occurrence passes, second is a duplicate (DOI was added by first)
        assert len(result) == 1
        assert result[0].title == "First"
        assert store.contains("10.1/dup")
