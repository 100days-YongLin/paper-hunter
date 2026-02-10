"""OA link resolver module for AutoPaper Hunter.

Resolves Open Access PDF download links for papers using their DOI.
Implements a fallback chain: Unpaywall → Semantic Scholar → PAYWALL_LOCKED.

Requirements:
  5.1 (Unpaywall first), 5.2 (extract best_oa_location.url),
  5.3 (fallback to Semantic Scholar), 5.4 (extract openAccessPdf.url),
  5.5 (mark PAYWALL_LOCKED when both fail)
"""

from __future__ import annotations

import logging
from typing import Optional

import httpx

from backend.config import settings
from backend.models import ResolveResult

logger = logging.getLogger(__name__)


class ResolveError(Exception):
    """Base exception for resolver errors."""


class UnpaywallResolver:
    """Resolve OA links via the Unpaywall API (Requirement 5.1, 5.2).

    Calls ``GET https://api.unpaywall.org/v2/{doi}?email={email}``
    and extracts ``best_oa_location.url`` from the response.
    """

    def __init__(self, base_url: str | None = None) -> None:
        self.base_url = (base_url or settings.unpaywall_api_url).rstrip("/")

    async def resolve(self, doi: str, email: str) -> str | None:
        """Query Unpaywall for an OA link.

        Args:
            doi: The paper's DOI.
            email: Contact email required by the Unpaywall API.

        Returns:
            The OA URL string if found, or ``None``.
        """
        url = f"{self.base_url}/{doi}"
        params = {"email": email}

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.get(url, params=params)

            if response.status_code == 404:
                logger.info("Unpaywall: DOI %s not found (404)", doi)
                return None

            response.raise_for_status()
            data = response.json()

        except httpx.TimeoutException:
            logger.warning("Unpaywall: timeout for DOI %s", doi)
            return None
        except httpx.HTTPStatusError as exc:
            logger.warning(
                "Unpaywall: HTTP %d for DOI %s: %s",
                exc.response.status_code,
                doi,
                exc,
            )
            return None
        except httpx.HTTPError as exc:
            logger.warning("Unpaywall: request failed for DOI %s: %s", doi, exc)
            return None
        except Exception as exc:
            logger.warning("Unpaywall: unexpected error for DOI %s: %s", doi, exc)
            return None

        return _extract_unpaywall_url(data)


class SemanticScholarResolver:
    """Resolve OA links via the Semantic Scholar API (Requirement 5.3, 5.4).

    Calls ``GET https://api.semanticscholar.org/graph/v1/paper/DOI:{doi}?fields=openAccessPdf``
    and extracts ``openAccessPdf.url`` from the response.
    """

    def __init__(self, base_url: str | None = None) -> None:
        self.base_url = (base_url or settings.semantic_scholar_api_url).rstrip("/")

    async def resolve(self, doi: str) -> str | None:
        """Query Semantic Scholar for an OA PDF link.

        Args:
            doi: The paper's DOI.

        Returns:
            The OA PDF URL string if found, or ``None``.
        """
        url = f"{self.base_url}/paper/DOI:{doi}"
        params = {"fields": "openAccessPdf"}

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.get(url, params=params)

            if response.status_code == 404:
                logger.info("Semantic Scholar: DOI %s not found (404)", doi)
                return None

            response.raise_for_status()
            data = response.json()

        except httpx.TimeoutException:
            logger.warning("Semantic Scholar: timeout for DOI %s", doi)
            return None
        except httpx.HTTPStatusError as exc:
            logger.warning(
                "Semantic Scholar: HTTP %d for DOI %s: %s",
                exc.response.status_code,
                doi,
                exc,
            )
            return None
        except httpx.HTTPError as exc:
            logger.warning(
                "Semantic Scholar: request failed for DOI %s: %s", doi, exc
            )
            return None
        except Exception as exc:
            logger.warning(
                "Semantic Scholar: unexpected error for DOI %s: %s", doi, exc
            )
            return None

        return _extract_semantic_scholar_url(data)


class OAResolver:
    """Orchestrate OA link resolution with fallback chain (Requirement 5.1–5.5).

    Resolution priority:
      1. Unpaywall API
      2. Semantic Scholar API
      3. Mark as PAYWALL_LOCKED
    """

    def __init__(
        self,
        unpaywall: UnpaywallResolver | None = None,
        semantic_scholar: SemanticScholarResolver | None = None,
        email: str | None = None,
    ) -> None:
        self.unpaywall = unpaywall or UnpaywallResolver()
        self.semantic_scholar = semantic_scholar or SemanticScholarResolver()
        self.email = email or settings.unpaywall_email

    async def resolve(self, doi: str) -> ResolveResult:
        """Resolve an OA download link for the given DOI.

        Tries Unpaywall first, then Semantic Scholar. If neither provides
        a link, returns a PAYWALL_LOCKED result.

        Args:
            doi: The paper's DOI.

        Returns:
            A ``ResolveResult`` with the resolved URL and source, or
            status ``"paywall_locked"`` if no OA link was found.
        """
        # Step 1: Try Unpaywall (Requirement 5.1, 5.2)
        unpaywall_url = await self.unpaywall.resolve(doi, self.email)
        if unpaywall_url:
            logger.info("Resolved DOI %s via Unpaywall: %s", doi, unpaywall_url)
            return ResolveResult(
                doi=doi,
                url=unpaywall_url,
                source="unpaywall",
                status="resolved",
            )

        # Step 2: Fallback to Semantic Scholar (Requirement 5.3, 5.4)
        ss_url = await self.semantic_scholar.resolve(doi)
        if ss_url:
            logger.info(
                "Resolved DOI %s via Semantic Scholar: %s", doi, ss_url
            )
            return ResolveResult(
                doi=doi,
                url=ss_url,
                source="semantic_scholar",
                status="resolved",
            )

        # Step 3: PAYWALL_LOCKED (Requirement 5.5)
        logger.info("DOI %s: no OA link found, marking as PAYWALL_LOCKED", doi)
        return ResolveResult(
            doi=doi,
            url=None,
            source=None,
            status="paywall_locked",
        )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _extract_unpaywall_url(data: dict) -> str | None:
    """Extract the best OA URL from an Unpaywall API response.

    The Unpaywall response contains a ``best_oa_location`` object with a
    ``url`` field when an OA version is available.

    Args:
        data: Parsed JSON response from Unpaywall.

    Returns:
        The OA URL string, or ``None`` if not available.
    """
    best_oa = data.get("best_oa_location")
    if best_oa and isinstance(best_oa, dict):
        url = best_oa.get("url")
        if url and isinstance(url, str) and url.strip():
            return url.strip()
    return None


def _extract_semantic_scholar_url(data: dict) -> str | None:
    """Extract the OA PDF URL from a Semantic Scholar API response.

    The response contains an ``openAccessPdf`` object with a ``url`` field
    when an OA PDF is available.

    Args:
        data: Parsed JSON response from Semantic Scholar.

    Returns:
        The OA PDF URL string, or ``None`` if not available.
    """
    oa_pdf = data.get("openAccessPdf")
    if oa_pdf and isinstance(oa_pdf, dict):
        url = oa_pdf.get("url")
        if url and isinstance(url, str) and url.strip():
            return url.strip()
    return None
