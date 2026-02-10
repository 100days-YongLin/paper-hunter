"""OA link resolver module for AutoPaper Hunter.

Resolves Open Access PDF download links for papers using their DOI.
Implements a fallback chain: Unpaywall → Semantic Scholar → Sci-Hub → PAYWALL_LOCKED.

Requirements:
  5.1 (Unpaywall first), 5.2 (extract best_oa_location.url),
  5.3 (fallback to Semantic Scholar), 5.4 (extract openAccessPdf.url),
  5.5 (mark PAYWALL_LOCKED when both fail)
"""

from __future__ import annotations

import logging
import re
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


class SciHubResolver:
    """Resolve PDF links via Sci-Hub mirrors.

    Tries multiple Sci-Hub mirrors in order. Fetches the Sci-Hub page for a DOI
    and extracts the embedded PDF URL from the HTML response.
    """

    _MIRRORS = [
        "https://sci-hub.ru",
        "https://sci-hub.st",
        "https://sci-hub.se",
    ]

    def __init__(self, timeout: float = 30.0) -> None:
        self.timeout = timeout

    async def resolve(self, doi: str) -> str | None:
        """Try Sci-Hub mirrors to find a PDF URL for the given DOI.

        Returns the direct PDF URL if found, or None.
        """
        for mirror in self._MIRRORS:
            url = f"{mirror}/{doi}"
            try:
                pdf_url = await self._try_mirror(url, mirror)
                if pdf_url:
                    return pdf_url
            except Exception as exc:
                logger.debug("Sci-Hub mirror %s failed for %s: %s", mirror, doi, exc)
                continue
        return None

    async def _try_mirror(self, url: str, mirror: str) -> str | None:
        """Fetch a single Sci-Hub mirror page and extract the PDF URL."""
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }
        async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=True) as client:
            response = await client.get(url, headers=headers)

        if response.status_code != 200:
            return None

        html = response.text
        return self._extract_pdf_url(html, mirror)

    @staticmethod
    def _extract_pdf_url(html: str, mirror: str) -> str | None:
        """Extract the PDF URL from Sci-Hub HTML.

        Sci-Hub embeds the PDF in an <iframe> or <embed> tag with id="pdf",
        or sometimes in a <button onclick="location.href='...'">.
        The src may be protocol-relative (//...) or absolute.
        """
        # Pattern 1: <iframe/embed id="pdf" src="...">
        match = re.search(
            r'<(?:iframe|embed)[^>]+?src=["\']([^"\']+)["\']',
            html,
            re.IGNORECASE,
        )
        if match:
            src = match.group(1)
            return _normalize_scihub_url(src, mirror)

        # Pattern 2: <button onclick="location.href='...pdf'">
        match = re.search(
            r"location\.href\s*=\s*['\"]([^'\"]+\.pdf[^'\"]*)['\"]",
            html,
            re.IGNORECASE,
        )
        if match:
            src = match.group(1)
            return _normalize_scihub_url(src, mirror)

        # Pattern 3: direct link in <a> with .pdf
        match = re.search(
            r'<a[^>]+href=["\']([^"\']+\.pdf[^"\']*)["\']',
            html,
            re.IGNORECASE,
        )
        if match:
            src = match.group(1)
            return _normalize_scihub_url(src, mirror)

        return None


class OAResolver:
    """Orchestrate OA link resolution with fallback chain (Requirement 5.1–5.5).

    Resolution priority:
      1. Direct ACM URL (for 10.1145/* DOIs — ACM is fully OA since Jan 2026)
      2. Unpaywall API
      3. Semantic Scholar API
      4. Sci-Hub mirrors
      5. Mark as PAYWALL_LOCKED
    """

    def __init__(
        self,
        unpaywall: UnpaywallResolver | None = None,
        semantic_scholar: SemanticScholarResolver | None = None,
        scihub: SciHubResolver | None = None,
        email: str | None = None,
    ) -> None:
        self.unpaywall = unpaywall or UnpaywallResolver()
        self.semantic_scholar = semantic_scholar or SemanticScholarResolver()
        self.scihub = scihub or SciHubResolver()
        self.email = email or settings.unpaywall_email

    async def resolve(self, doi: str) -> ResolveResult:
        """Resolve an OA download link for the given DOI.

        Tries ACM direct → Unpaywall → Semantic Scholar → Sci-Hub.
        """
        # Step 0: ACM DOIs — direct PDF URL (ACM fully OA since Jan 2026)
        if doi.startswith("10.1145/"):
            acm_url = f"https://dl.acm.org/doi/pdf/{doi}"
            logger.info("ACM DOI %s → direct URL: %s", doi, acm_url)
            return ResolveResult(
                doi=doi,
                url=acm_url,
                source="acm_direct",
                status="resolved",
            )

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

        # Step 3: Fallback to Sci-Hub
        scihub_url = await self.scihub.resolve(doi)
        if scihub_url:
            logger.info("Resolved DOI %s via Sci-Hub: %s", doi, scihub_url)
            return ResolveResult(
                doi=doi,
                url=scihub_url,
                source="scihub",
                status="resolved",
            )

        # Step 4: PAYWALL_LOCKED (Requirement 5.5)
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


def _normalize_scihub_url(src: str, mirror: str) -> str:
    """Normalize a Sci-Hub PDF URL (may be protocol-relative or relative)."""
    src = src.strip()
    if src.startswith("//"):
        return "https:" + src
    if src.startswith("/"):
        return mirror.rstrip("/") + src
    if src.startswith("http"):
        return src
    return mirror.rstrip("/") + "/" + src
