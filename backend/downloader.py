"""PDF download manager for AutoPaper Hunter.

Provides the PdfDownloader class which handles:
- Downloading PDFs with a spoofed browser User-Agent header (Req 6.1)
- Validating downloaded files by checking for the %PDF magic header (Req 6.2, 6.3)
- Exponential backoff retry on failure: 2s, 4s, 8s — up to 3 attempts (Req 6.4)
- Recording permanently failed downloads to FailedDownloadStore (Req 6.5)

Requirements: 6.1, 6.2, 6.3, 6.4, 6.5
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import httpx

from backend.models import DownloadResult
from backend.storage import FailedDownloadStore

logger = logging.getLogger(__name__)

# Realistic browser User-Agent to avoid bot detection (Requirement 6.1)
_FAKE_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)


class PdfDownloader:
    """Download PDFs with retry, validation, and failure tracking.

    Attributes:
        MAX_RETRIES: Maximum number of download attempts (3).
        BACKOFF_BASE: Base for exponential backoff in seconds (2).
            Delays: 2^1=2s, 2^2=4s, 2^3=8s.
    """

    MAX_RETRIES: int = 3
    BACKOFF_BASE: int = 2  # exponential backoff base (seconds)

    def __init__(
        self,
        failed_store: Optional[FailedDownloadStore] = None,
        timeout: float = 60.0,
    ) -> None:
        """Initialise the downloader.

        Args:
            failed_store: Store for recording permanently failed downloads.
                If ``None``, failures are logged but not persisted.
            timeout: HTTP request timeout in seconds.
        """
        self._failed_store = failed_store
        self._timeout = timeout

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def download(
        self, url: str, dest_path: str, doi: str
    ) -> DownloadResult:
        """Download a PDF from *url* to *dest_path*.

        The method:
        1. Sends an HTTP GET with a spoofed User-Agent header.
        2. Writes the response body to *dest_path*.
        3. Validates the file starts with ``%PDF``.
        4. On any failure (network, HTTP error, invalid PDF), retries up to
           ``MAX_RETRIES`` times with exponential backoff (2s / 4s / 8s).
        5. If all retries are exhausted, records the failure in the
           ``FailedDownloadStore``.

        Args:
            url: Remote URL of the PDF.
            dest_path: Local filesystem path to save the file.
            doi: The paper's DOI (used for result tracking and failure logging).

        Returns:
            A ``DownloadResult`` indicating success or failure.
        """
        last_error: str = ""

        for attempt in range(1, self.MAX_RETRIES + 1):
            try:
                last_error = await self._try_download(url, dest_path)
                if last_error == "":
                    # Success
                    return DownloadResult(
                        success=True, doi=doi, pdf_path=dest_path
                    )
            except Exception as exc:  # noqa: BLE001
                last_error = f"{type(exc).__name__}: {exc}"

            logger.warning(
                "Download attempt %d/%d failed for %s: %s",
                attempt,
                self.MAX_RETRIES,
                doi,
                last_error,
            )

            # Exponential backoff before next retry (skip after last attempt)
            if attempt < self.MAX_RETRIES:
                delay = self.BACKOFF_BASE ** attempt  # 2, 4, 8
                await asyncio.sleep(delay)

        # All retries exhausted — record failure
        self._record_failure(doi=doi, url=url, reason=last_error)

        # Clean up partial file
        self._remove_file(dest_path)

        return DownloadResult(
            success=False,
            doi=doi,
            pdf_path=None,
            error=last_error,
        )

    def validate_pdf(self, file_path: str) -> bool:
        """Check whether *file_path* begins with the ``%PDF`` magic bytes.

        Args:
            file_path: Path to the file to validate.

        Returns:
            ``True`` if the first 4 bytes are ``%PDF``, ``False`` otherwise.
        """
        try:
            with open(file_path, "rb") as fh:
                header = fh.read(4)
            return header == b"%PDF"
        except (OSError, IOError):
            return False

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _try_download(self, url: str, dest_path: str) -> str:
        """Attempt a single download.  Returns ``""`` on success or an error string."""
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.get(
                url,
                headers={"User-Agent": _FAKE_USER_AGENT},
                follow_redirects=True,
            )
            response.raise_for_status()

        # Write to disk
        dest = Path(dest_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(response.content)

        # Validate %PDF header
        if not self.validate_pdf(dest_path):
            self._remove_file(dest_path)
            return "Invalid PDF: file header does not start with %PDF"

        return ""

    def _record_failure(self, *, doi: str, url: str, reason: str) -> None:
        """Persist a failed download record if a store is configured."""
        if self._failed_store is None:
            return
        self._failed_store.add(
            {
                "doi": doi,
                "reason": reason,
                "url": url,
                "timestamp": datetime.now(tz=timezone.utc).isoformat(),
            }
        )

    @staticmethod
    def _remove_file(path: str) -> None:
        """Silently remove a file if it exists."""
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            pass
