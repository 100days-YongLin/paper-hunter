"""PDF download manager for AutoPaper Hunter.

Provides the PdfDownloader class which handles:
- Downloading PDFs with a spoofed browser User-Agent header (Req 6.1)
- Validating downloaded files by checking for the %PDF magic header (Req 6.2, 6.3)
- Exponential backoff retry on failure: 2s, 4s, 8s — up to 3 attempts (Req 6.4)
- Recording permanently failed downloads to FailedDownloadStore (Req 6.5)
- Cloudflare bypass via browser-based cookie extraction for 403 errors

Requirements: 6.1, 6.2, 6.3, 6.4, 6.5
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Optional

import httpx

from backend.models import DownloadResult
from backend.storage import FailedDownloadStore

if TYPE_CHECKING:
    from backend.cf_session import CfSessionManager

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
    """

    MAX_RETRIES: int = 3
    BACKOFF_BASE: int = 2

    def __init__(
        self,
        failed_store: Optional[FailedDownloadStore] = None,
        timeout: float = 60.0,
        cf_session: Optional[CfSessionManager] = None,
    ) -> None:
        self._failed_store = failed_store
        self._timeout = timeout
        self._cf_session = cf_session

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def download(
        self, url: str, dest_path: str, doi: str
    ) -> DownloadResult:
        """Download a PDF from *url* to *dest_path*.

        Flow:
        1. Try normal httpx download with retries.
        2. On 403 (Cloudflare), check for cached CF credentials.
        3. If no cached creds, trigger browser-based CF verification.
        4. Retry download with CF cookies.
        """
        last_error: str = ""
        got_403 = False

        # --- Phase 1: Try normal download ---
        for attempt in range(1, self.MAX_RETRIES + 1):
            try:
                last_error = await self._try_download(url, dest_path)
                if last_error == "":
                    return DownloadResult(success=True, doi=doi, pdf_path=dest_path)
            except httpx.HTTPStatusError as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                if exc.response.status_code in (401, 403):
                    got_403 = exc.response.status_code == 403
                    logger.warning(
                        "Download blocked (HTTP %d) for %s, skipping retries",
                        exc.response.status_code, doi,
                    )
                    break
            except Exception as exc:
                last_error = f"{type(exc).__name__}: {exc}"

            logger.warning(
                "Download attempt %d/%d failed for %s: %s",
                attempt, self.MAX_RETRIES, doi, last_error,
            )
            if attempt < self.MAX_RETRIES:
                await asyncio.sleep(self.BACKOFF_BASE ** attempt)

        # --- Phase 2: Cloudflare bypass via browser cookie ---
        if got_403 and self._cf_session is not None:
            logger.info("Attempting CF bypass for %s via browser session...", doi)
            creds = await self._cf_session.get_credentials(url)
            if creds and creds.is_valid:
                cf_err = await self._try_download_with_cookies(
                    url, dest_path, creds.cookie_header, creds.user_agent
                )
                if cf_err == "":
                    return DownloadResult(success=True, doi=doi, pdf_path=dest_path)
                last_error = f"CF bypass download failed: {cf_err}"
                logger.warning("CF cookie download failed for %s: %s", doi, cf_err)
            else:
                last_error = "Cloudflare verification failed or timed out"
                logger.warning("CF verification failed for %s", doi)

        # --- All attempts exhausted ---
        self._record_failure(doi=doi, url=url, reason=last_error)
        self._remove_file(dest_path)
        return DownloadResult(success=False, doi=doi, pdf_path=None, error=last_error)

    def validate_pdf(self, file_path: str) -> bool:
        """Check whether *file_path* begins with the ``%PDF`` magic bytes."""
        try:
            with open(file_path, "rb") as fh:
                return fh.read(4) == b"%PDF"
        except (OSError, IOError):
            return False

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _try_download(self, url: str, dest_path: str) -> str:
        """Normal download attempt. Returns ``""`` on success or error string."""
        headers = {
            "User-Agent": _FAKE_USER_AGENT,
            "Accept": "application/pdf,*/*",
            "Accept-Language": "en-US,en;q=0.9",
            "Referer": url,
        }
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.get(url, headers=headers, follow_redirects=True)
            response.raise_for_status()

        dest = Path(dest_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(response.content)

        if not self.validate_pdf(dest_path):
            self._remove_file(dest_path)
            return "Invalid PDF: file header does not start with %PDF"
        return ""

    async def _try_download_with_cookies(
        self, url: str, dest_path: str, cookie_header: str, user_agent: str
    ) -> str:
        """Download using CF bypass cookies. Returns ``""`` on success."""
        headers = {
            "User-Agent": user_agent,
            "Cookie": cookie_header,
            "Accept": "application/pdf,*/*",
            "Accept-Language": "en-US,en;q=0.9",
        }
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.get(url, headers=headers, follow_redirects=True)
            response.raise_for_status()

        dest = Path(dest_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(response.content)

        if not self.validate_pdf(dest_path):
            self._remove_file(dest_path)
            return "Invalid PDF with CF cookies (not %PDF header)"
        return ""

    def _record_failure(self, *, doi: str, url: str, reason: str) -> None:
        """Persist a failed download record if a store is configured."""
        if self._failed_store is None:
            return
        self._failed_store.add({
            "doi": doi,
            "reason": reason,
            "url": url,
            "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        })

    @staticmethod
    def _remove_file(path: str) -> None:
        """Silently remove a file if it exists."""
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            pass
