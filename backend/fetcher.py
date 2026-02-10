"""Fetcher module for AutoPaper Hunter.

Provides DblpFetcher for retrieving paper metadata from the DBLP API,
CrossrefFetcher for retrieving journal paper metadata from the Crossref API,
and PaperFilter for keyword filtering and DOI-based deduplication.

Requirements:
  1.1 — Fetch all papers for a given conference (DOI, title, authors)
  1.2 — Fetch journal papers via Crossref API (DOI, title, authors)
  1.3 — Log errors and return descriptive error messages on DBLP API failure/timeout
  1.4 — Log errors and return descriptive error messages on Crossref API failure/timeout
  2.1 — Filter papers by keywords (case-insensitive title matching)
  2.2 — Deduplicate against local DOI records
  2.3 — Skip papers whose DOI already exists in local records
  2.4 — Add new paper DOIs to the dedup record after passing filter+dedup
  2.5 — Skip keyword filtering when keyword list is empty
  8.2 — Support incremental updates via from-update-date parameter
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from backend.config import settings
from backend.models import PaperMetadata
from backend.storage import DedupStore

logger = logging.getLogger(__name__)

# Maximum results per DBLP API request (API caps at 1000)
_DBLP_MAX_HITS_PER_REQUEST = 1000


class DblpFetchError(Exception):
    """Raised when the DBLP API returns an error or is unreachable."""


class DblpFetcher:
    """Fetches paper metadata from the DBLP search/publ API.

    Supports multiple *venue_key* formats:

    * **Full proceeding path** (2+ slashes, e.g. ``conf/chi/chi2024``):
      uses the ``toc:db/{venue_key}.bht:`` facet query.
    * **Category/short name** (1 slash, e.g. ``conf/chi``):
      uses the ``stream:streams/{venue_key}:`` query to fetch the entire
      conference series.
    * **Short name only** (no slashes, e.g. ``chi``, ``uist``):
      assumes a conference and uses ``stream:streams/conf/{venue_key}:``.

    Parameters
    ----------
    base_url:
        DBLP search API base URL.  Defaults to ``settings.dblp_api_url``.
    timeout:
        HTTP request timeout in seconds.  Defaults to 30.
    """

    def __init__(
        self,
        base_url: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.base_url = base_url or settings.dblp_api_url
        self.timeout = timeout

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def fetch_conference(self, venue_key: str) -> list[PaperMetadata]:
        """Fetch all papers for a conference from DBLP.

        Parameters
        ----------
        venue_key:
            DBLP venue key.  Accepted formats:

            * Full proceeding path — ``"conf/chi/chi2024"``
              → query ``toc:db/conf/chi/chi2024.bht:``
            * Category + short name — ``"conf/chi"``
              → query ``stream:streams/conf/chi:``
            * Short name only — ``"chi"``
              → query ``stream:streams/conf/chi:``

        Returns
        -------
        list[PaperMetadata]
            Parsed paper metadata.  Papers without a DOI are skipped.

        Raises
        ------
        DblpFetchError
            On HTTP errors, timeouts, or unexpected response structure.
        """
        papers: list[PaperMetadata] = []
        offset = 0

        while True:
            raw_hits, total = await self._fetch_page(venue_key, offset)
            for hit in raw_hits:
                paper = self._parse_hit(hit)
                if paper is not None:
                    papers.append(paper)

            offset += len(raw_hits)
            if offset >= total or len(raw_hits) == 0:
                break

        logger.info(
            "DBLP fetch complete for '%s': %d papers retrieved (total hits: %d)",
            venue_key,
            len(papers),
            total if papers or offset > 0 else 0,
        )
        return papers

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _build_query(venue_key: str) -> str:
        """Build the appropriate DBLP search query for a given *venue_key*.

        Routing logic:

        * **≥ 2 slashes** (e.g. ``conf/chi/chi2024``): full proceeding path
          → ``toc:db/{venue_key}.bht:``
        * **1 slash** (e.g. ``conf/chi``): category + short name
          → ``stream:streams/{venue_key}:``
        * **0 slashes** (e.g. ``chi``): short name only, assume ``conf/``
          → ``stream:streams/conf/{venue_key}:``
        """
        stripped = venue_key.strip("/")
        slash_count = stripped.count("/")

        if slash_count >= 2:
            # Full proceeding path — use toc: facet
            return f"toc:db/{stripped}.bht:"
        elif slash_count == 1:
            # Category + short name (e.g. "conf/chi") — use stream:
            return f"stream:streams/{stripped}:"
        else:
            # Short name only (e.g. "chi") — assume conference
            return f"stream:streams/conf/{stripped}:"

    async def _fetch_page(
        self, venue_key: str, offset: int
    ) -> tuple[list[dict[str, Any]], int]:
        """Fetch a single page of results from the DBLP API.

        Returns
        -------
        tuple[list[dict], int]
            (list of raw hit dicts, total number of hits reported by API)
        """
        query = self._build_query(venue_key)
        params = {
            "q": query,
            "format": "json",
            "h": _DBLP_MAX_HITS_PER_REQUEST,
            "f": offset,
        }

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.get(self.base_url, params=params)
                response.raise_for_status()
        except httpx.TimeoutException as exc:
            msg = f"DBLP API timeout for venue '{venue_key}': {exc}"
            logger.error(msg)
            raise DblpFetchError(msg) from exc
        except httpx.HTTPStatusError as exc:
            msg = (
                f"DBLP API HTTP error for venue '{venue_key}': "
                f"{exc.response.status_code} {exc.response.reason_phrase}"
            )
            logger.error(msg)
            raise DblpFetchError(msg) from exc
        except httpx.HTTPError as exc:
            msg = f"DBLP API request failed for venue '{venue_key}': {exc}"
            logger.error(msg)
            raise DblpFetchError(msg) from exc

        try:
            data = response.json()
        except Exception as exc:
            msg = f"DBLP API returned invalid JSON for venue '{venue_key}'"
            logger.error(msg)
            raise DblpFetchError(msg) from exc

        return self._extract_hits(data, venue_key)

    def _extract_hits(
        self, data: dict[str, Any], venue_key: str
    ) -> tuple[list[dict[str, Any]], int]:
        """Extract the hit list and total count from a DBLP JSON response.

        Returns
        -------
        tuple[list[dict], int]
            (list of raw hit dicts, total number of hits)

        Raises
        ------
        DblpFetchError
            If the response structure is unexpected.
        """
        try:
            result = data["result"]
            hits_section = result["hits"]
            total = int(hits_section["@total"])
        except (KeyError, TypeError, ValueError) as exc:
            msg = f"Unexpected DBLP response structure for venue '{venue_key}'"
            logger.error(msg)
            raise DblpFetchError(msg) from exc

        if total == 0:
            return [], 0

        raw_hits = hits_section.get("hit", [])
        # DBLP may return a single hit as a dict instead of a list
        if isinstance(raw_hits, dict):
            raw_hits = [raw_hits]

        return raw_hits, total

    @staticmethod
    def _parse_hit(hit: dict[str, Any]) -> PaperMetadata | None:
        """Parse a single DBLP hit dict into a PaperMetadata.

        Returns ``None`` if the hit lacks a DOI (required field).
        """
        info = hit.get("info", {})

        doi = info.get("doi")
        if not doi:
            logger.debug("Skipping DBLP hit without DOI: %s", info.get("title", "?"))
            return None

        title = info.get("title", "")
        venue = info.get("venue", "")

        # Year — DBLP returns as string
        year_str = info.get("year", "0")
        try:
            year = int(year_str)
        except (ValueError, TypeError):
            year = 0

        # Authors — DBLP returns a list of dicts, or a single dict for one author
        authors = _extract_authors(info)

        return PaperMetadata(
            doi=doi,
            title=title,
            authors=authors,
            year=year,
            venue=venue,
            source="dblp",
        )


def _extract_authors(info: dict[str, Any]) -> list[str]:
    """Extract author name strings from a DBLP ``info`` block.

    Handles both the list-of-dicts and single-dict cases that the
    DBLP JSON API may return.
    """
    authors_section = info.get("authors")
    if not authors_section:
        return []

    raw = authors_section.get("author", [])

    if isinstance(raw, dict):
        # Single author — returned as a plain dict
        raw = [raw]

    names: list[str] = []
    for entry in raw:
        if isinstance(entry, dict):
            name = entry.get("text", "")
        elif isinstance(entry, str):
            name = entry
        else:
            continue
        if name:
            names.append(name)

    return names


# ---------------------------------------------------------------------------
# Crossref Fetcher (Requirements 1.2, 1.4, 8.2)
# ---------------------------------------------------------------------------

# Default number of results per Crossref API page
_CROSSREF_ROWS_PER_PAGE = 100


class CrossrefFetchError(Exception):
    """Raised when the Crossref API returns an error or is unreachable."""


class CrossrefFetcher:
    """Fetches paper metadata from the Crossref API for a given journal ISSN.

    Uses the ``/journals/{issn}/works`` endpoint with cursor-based pagination
    to retrieve all papers.  Supports the ``from-update-date`` filter for
    incremental updates (Requirement 8.2).

    Parameters
    ----------
    base_url:
        Crossref API base URL.  Defaults to ``settings.crossref_api_url``.
    timeout:
        HTTP request timeout in seconds.  Defaults to 30.
    rows_per_page:
        Number of results per API page.  Defaults to 100.
    """

    def __init__(
        self,
        base_url: str | None = None,
        timeout: float = 30.0,
        rows_per_page: int = _CROSSREF_ROWS_PER_PAGE,
    ) -> None:
        self.base_url = base_url or settings.crossref_api_url
        self.timeout = timeout
        self.rows_per_page = rows_per_page

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def fetch_journal(
        self,
        issn: str,
        from_update_date: str | None = None,
    ) -> list[PaperMetadata]:
        """Fetch all papers for a journal from Crossref.

        Parameters
        ----------
        issn:
            The journal ISSN (e.g. ``"0001-0782"``).
        from_update_date:
            Optional ISO date string (``YYYY-MM-DD``) to restrict results to
            papers updated on or after this date.  Used for incremental
            updates (Requirement 8.2).

        Returns
        -------
        list[PaperMetadata]
            Parsed paper metadata.  Items without a DOI are skipped.

        Raises
        ------
        CrossrefFetchError
            On HTTP errors, timeouts, or unexpected response structure.
        """
        papers: list[PaperMetadata] = []
        cursor = "*"  # Crossref deep-paging initial cursor

        while True:
            items, next_cursor = await self._fetch_page(
                issn, cursor, from_update_date
            )
            for item in items:
                paper = self._parse_item(item)
                if paper is not None:
                    papers.append(paper)

            # Stop when no more results or cursor doesn't advance
            if not items or next_cursor is None or next_cursor == cursor:
                break
            cursor = next_cursor

        logger.info(
            "Crossref fetch complete for ISSN '%s': %d papers retrieved",
            issn,
            len(papers),
        )
        return papers

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _fetch_page(
        self,
        issn: str,
        cursor: str,
        from_update_date: str | None,
    ) -> tuple[list[dict[str, Any]], str | None]:
        """Fetch a single page of results from the Crossref API.

        Returns
        -------
        tuple[list[dict], str | None]
            (list of raw item dicts, next cursor or None)
        """
        url = f"{self.base_url}/journals/{issn}/works"
        params: dict[str, Any] = {
            "rows": self.rows_per_page,
            "cursor": cursor,
        }
        if from_update_date:
            params["filter"] = f"from-update-date:{from_update_date}"

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.get(url, params=params)
                response.raise_for_status()
        except httpx.TimeoutException as exc:
            msg = f"Crossref API timeout for ISSN '{issn}': {exc}"
            logger.error(msg)
            raise CrossrefFetchError(msg) from exc
        except httpx.HTTPStatusError as exc:
            msg = (
                f"Crossref API HTTP error for ISSN '{issn}': "
                f"{exc.response.status_code} {exc.response.reason_phrase}"
            )
            logger.error(msg)
            raise CrossrefFetchError(msg) from exc
        except httpx.HTTPError as exc:
            msg = f"Crossref API request failed for ISSN '{issn}': {exc}"
            logger.error(msg)
            raise CrossrefFetchError(msg) from exc

        try:
            data = response.json()
        except Exception as exc:
            msg = f"Crossref API returned invalid JSON for ISSN '{issn}'"
            logger.error(msg)
            raise CrossrefFetchError(msg) from exc

        return self._extract_items(data, issn)

    def _extract_items(
        self, data: dict[str, Any], issn: str
    ) -> tuple[list[dict[str, Any]], str | None]:
        """Extract the items list and next cursor from a Crossref JSON response.

        Returns
        -------
        tuple[list[dict], str | None]
            (list of raw item dicts, next cursor or None)

        Raises
        ------
        CrossrefFetchError
            If the response structure is unexpected.
        """
        try:
            message = data["message"]
            items = message.get("items", [])
        except (KeyError, TypeError) as exc:
            msg = f"Unexpected Crossref response structure for ISSN '{issn}'"
            logger.error(msg)
            raise CrossrefFetchError(msg) from exc

        next_cursor = message.get("next-cursor")
        return items, next_cursor

    @staticmethod
    def _parse_item(item: dict[str, Any]) -> PaperMetadata | None:
        """Parse a single Crossref work item into a PaperMetadata.

        Returns ``None`` if the item lacks a DOI (required field).
        """
        doi = item.get("DOI")
        if not doi:
            logger.debug(
                "Skipping Crossref item without DOI: %s",
                item.get("title", ["?"])[0] if item.get("title") else "?",
            )
            return None

        # Title — Crossref returns a list of title strings
        title_list = item.get("title", [])
        title = title_list[0] if title_list else ""

        # Authors — Crossref returns a list of author objects with given/family
        authors = _extract_crossref_authors(item.get("author", []))

        # Year — from published-date-parts or issued date-parts
        year = _extract_crossref_year(item)

        # Venue — container-title (journal name)
        container_titles = item.get("container-title", [])
        venue = container_titles[0] if container_titles else ""

        # Abstract — may be present as HTML or plain text
        abstract = item.get("abstract")

        return PaperMetadata(
            doi=doi,
            title=title,
            authors=authors,
            year=year,
            venue=venue,
            source="crossref",
            abstract=abstract,
        )


def _extract_crossref_authors(author_list: list[dict[str, Any]]) -> list[str]:
    """Extract author name strings from Crossref author objects.

    Each author object typically has ``given`` and ``family`` fields.
    Falls back to ``name`` field for organizational authors.
    """
    names: list[str] = []
    for author in author_list:
        given = author.get("given", "")
        family = author.get("family", "")
        if given and family:
            names.append(f"{given} {family}")
        elif family:
            names.append(family)
        elif given:
            names.append(given)
        elif author.get("name"):
            # Organizational author
            names.append(author["name"])
    return names


def _extract_crossref_year(item: dict[str, Any]) -> int:
    """Extract publication year from a Crossref work item.

    Tries ``published-date-parts`` first, then ``issued``, then ``created``.
    Returns 0 if no valid year can be extracted.
    """
    for date_field in ("published", "issued", "created"):
        date_parts = item.get(date_field, {})
        if isinstance(date_parts, dict):
            parts = date_parts.get("date-parts", [])
            if parts and isinstance(parts[0], list) and len(parts[0]) > 0:
                try:
                    return int(parts[0][0])
                except (ValueError, TypeError):
                    continue
    return 0


# ---------------------------------------------------------------------------
# Paper Filter & Deduplicator (Requirements 2.1–2.5)
# ---------------------------------------------------------------------------


class PaperFilter:
    """Filters and deduplicates papers based on keywords and local DOI records.

    Provides two independent operations that are typically used in sequence:
    1. ``filter_by_keywords`` — retains only papers whose title contains at
       least one keyword (case-insensitive).  When the keyword list is empty
       the filter is skipped and all papers are returned (Requirement 2.5).
    2. ``deduplicate`` — removes papers whose DOI already exists in the
       ``DedupStore`` and registers newly-seen DOIs (Requirements 2.2–2.4).
    """

    def filter_by_keywords(
        self,
        papers: list[PaperMetadata],
        keywords: list[str],
    ) -> list[PaperMetadata]:
        """Return papers whose title contains at least one keyword.

        Matching is **case-insensitive**.  If *keywords* is empty, all papers
        are returned without filtering (Requirement 2.5).

        Parameters
        ----------
        papers:
            List of papers to filter.
        keywords:
            Keywords to match against paper titles.  An empty list disables
            filtering.

        Returns
        -------
        list[PaperMetadata]
            Papers that passed the keyword filter.
        """
        if not keywords:
            logger.debug("Keyword list is empty — skipping keyword filter")
            return list(papers)

        lower_keywords = [kw.lower() for kw in keywords]
        result: list[PaperMetadata] = []
        for paper in papers:
            title_lower = paper.title.lower()
            if any(kw in title_lower for kw in lower_keywords):
                result.append(paper)

        logger.info(
            "Keyword filter: %d/%d papers retained (keywords=%s)",
            len(result),
            len(papers),
            keywords,
        )
        return result

    def deduplicate(
        self,
        papers: list[PaperMetadata],
        dedup_store: DedupStore,
    ) -> list[PaperMetadata]:
        """Remove papers whose DOI already exists in *dedup_store*.

        Papers that pass deduplication have their DOI added to the store
        (Requirement 2.4).  Papers whose DOI is already recorded are skipped
        and logged as duplicates (Requirement 2.3).

        Parameters
        ----------
        papers:
            List of papers to deduplicate.
        dedup_store:
            The ``DedupStore`` instance holding previously-seen DOIs.

        Returns
        -------
        list[PaperMetadata]
            Papers with DOIs not previously recorded.
        """
        new_papers: list[PaperMetadata] = []
        skipped = 0

        for paper in papers:
            if dedup_store.contains(paper.doi):
                logger.debug("Duplicate DOI skipped: %s", paper.doi)
                skipped += 1
                continue
            # Register the new DOI (Requirement 2.4)
            dedup_store.add(paper.doi)
            new_papers.append(paper)

        logger.info(
            "Deduplication: %d new, %d duplicates skipped (out of %d)",
            len(new_papers),
            skipped,
            len(papers),
        )
        return new_papers
