"""Tests for backend.downloader — PdfDownloader.

Validates PDF downloading with spoofed User-Agent, %PDF header validation,
exponential backoff retry logic, and failure recording.

Requirements:
  6.1 (spoofed User-Agent), 6.2 (%PDF header check),
  6.3 (non-PDF marked as failure), 6.4 (retry with exponential backoff),
  6.5 (failed downloads recorded to FailedDownloadStore)
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from backend.downloader import PdfDownloader, _FAKE_USER_AGENT
from backend.storage import FailedDownloadStore


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# Minimal valid PDF content (starts with %PDF magic bytes)
_VALID_PDF_BYTES = b"%PDF-1.4 fake-pdf-content-for-testing"

# Content that is NOT a valid PDF
_INVALID_PDF_BYTES = b"<html><body>Not a PDF</body></html>"


def _mock_response(
    content: bytes = _VALID_PDF_BYTES,
    status_code: int = 200,
) -> httpx.Response:
    """Create a mock httpx.Response with the given content and status."""
    return httpx.Response(
        status_code=status_code,
        content=content,
        request=httpx.Request("GET", "https://example.com/paper.pdf"),
    )


# ===========================================================================
# Tests — validate_pdf
# ===========================================================================


class TestValidatePdf:
    """Verify %PDF header validation (Requirements 6.2, 6.3)."""

    def test_valid_pdf_header(self, tmp_path: Path):
        """A file starting with %PDF should be valid."""
        pdf_file = tmp_path / "paper.pdf"
        pdf_file.write_bytes(_VALID_PDF_BYTES)
        downloader = PdfDownloader()
        assert downloader.validate_pdf(str(pdf_file)) is True

    def test_invalid_pdf_header(self, tmp_path: Path):
        """A file NOT starting with %PDF should be invalid."""
        html_file = tmp_path / "paper.pdf"
        html_file.write_bytes(_INVALID_PDF_BYTES)
        downloader = PdfDownloader()
        assert downloader.validate_pdf(str(html_file)) is False

    def test_empty_file(self, tmp_path: Path):
        """An empty file should be invalid."""
        empty_file = tmp_path / "empty.pdf"
        empty_file.write_bytes(b"")
        downloader = PdfDownloader()
        assert downloader.validate_pdf(str(empty_file)) is False

    def test_short_file(self, tmp_path: Path):
        """A file shorter than 4 bytes should be invalid."""
        short_file = tmp_path / "short.pdf"
        short_file.write_bytes(b"%PD")
        downloader = PdfDownloader()
        assert downloader.validate_pdf(str(short_file)) is False

    def test_nonexistent_file(self, tmp_path: Path):
        """A nonexistent file should return False (not raise)."""
        downloader = PdfDownloader()
        assert downloader.validate_pdf(str(tmp_path / "no_such_file.pdf")) is False

    def test_exact_pdf_header(self, tmp_path: Path):
        """Exactly the 4 bytes %PDF should be valid."""
        pdf_file = tmp_path / "minimal.pdf"
        pdf_file.write_bytes(b"%PDF")
        downloader = PdfDownloader()
        assert downloader.validate_pdf(str(pdf_file)) is True

    def test_pdf_header_with_version(self, tmp_path: Path):
        """A realistic %PDF-1.7 header should be valid."""
        pdf_file = tmp_path / "real.pdf"
        pdf_file.write_bytes(b"%PDF-1.7\n1 0 obj\n")
        downloader = PdfDownloader()
        assert downloader.validate_pdf(str(pdf_file)) is True


# ===========================================================================
# Tests — User-Agent header (Requirement 6.1)
# ===========================================================================


class TestUserAgent:
    """Verify that download requests use a spoofed browser User-Agent."""

    @pytest.mark.asyncio
    async def test_user_agent_header_is_set(self, tmp_path: Path):
        """The HTTP request should include a realistic browser User-Agent."""
        dest = str(tmp_path / "paper.pdf")
        downloader = PdfDownloader()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(_VALID_PDF_BYTES)
            await downloader.download(
                "https://example.com/paper.pdf", dest, "10.1145/12345"
            )

        # Inspect the headers passed to the GET call
        call_kwargs = mock_get.call_args
        headers = call_kwargs.kwargs.get("headers") or call_kwargs[1].get("headers", {})
        assert headers.get("User-Agent") == _FAKE_USER_AGENT

    @pytest.mark.asyncio
    async def test_user_agent_looks_like_browser(self):
        """The User-Agent string should contain typical browser identifiers."""
        assert "Mozilla" in _FAKE_USER_AGENT
        assert "Chrome" in _FAKE_USER_AGENT


# ===========================================================================
# Tests — Successful download
# ===========================================================================


class TestDownloadSuccess:
    """Verify successful download flow."""

    @pytest.mark.asyncio
    async def test_successful_download_returns_success(self, tmp_path: Path):
        """A valid PDF download should return success=True with the dest path."""
        dest = str(tmp_path / "paper.pdf")
        downloader = PdfDownloader()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(_VALID_PDF_BYTES)
            result = await downloader.download(
                "https://example.com/paper.pdf", dest, "10.1145/12345"
            )

        assert result.success is True
        assert result.doi == "10.1145/12345"
        assert result.pdf_path == dest
        assert result.error is None

    @pytest.mark.asyncio
    async def test_file_written_to_disk(self, tmp_path: Path):
        """The downloaded content should be written to the destination file."""
        dest = str(tmp_path / "paper.pdf")
        downloader = PdfDownloader()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(_VALID_PDF_BYTES)
            await downloader.download(
                "https://example.com/paper.pdf", dest, "10.1145/12345"
            )

        assert Path(dest).exists()
        assert Path(dest).read_bytes() == _VALID_PDF_BYTES

    @pytest.mark.asyncio
    async def test_creates_parent_directories(self, tmp_path: Path):
        """Intermediate directories should be created automatically."""
        dest = str(tmp_path / "sub" / "dir" / "paper.pdf")
        downloader = PdfDownloader()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(_VALID_PDF_BYTES)
            result = await downloader.download(
                "https://example.com/paper.pdf", dest, "10.1145/12345"
            )

        assert result.success is True
        assert Path(dest).exists()


# ===========================================================================
# Tests — Invalid PDF response (Requirement 6.3)
# ===========================================================================


class TestInvalidPdfResponse:
    """Verify that non-PDF responses are rejected after all retries."""

    @pytest.mark.asyncio
    async def test_non_pdf_response_fails(self, tmp_path: Path):
        """An HTML response (no %PDF header) should fail after retries."""
        dest = str(tmp_path / "paper.pdf")
        failed_store = FailedDownloadStore(tmp_path / "failed.json")
        downloader = PdfDownloader(failed_store=failed_store)

        with (
            patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get,
            patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep,
        ):
            mock_get.return_value = _mock_response(_INVALID_PDF_BYTES)
            result = await downloader.download(
                "https://example.com/paper.pdf", dest, "10.1145/12345"
            )

        assert result.success is False
        assert result.doi == "10.1145/12345"
        assert "PDF" in (result.error or "")

    @pytest.mark.asyncio
    async def test_non_pdf_file_cleaned_up(self, tmp_path: Path):
        """Invalid PDF files should be removed from disk."""
        dest = str(tmp_path / "paper.pdf")
        downloader = PdfDownloader()

        with (
            patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get,
            patch("asyncio.sleep", new_callable=AsyncMock),
        ):
            mock_get.return_value = _mock_response(_INVALID_PDF_BYTES)
            await downloader.download(
                "https://example.com/paper.pdf", dest, "10.1145/12345"
            )

        assert not Path(dest).exists()


# ===========================================================================
# Tests — Retry with exponential backoff (Requirement 6.4)
# ===========================================================================


class TestRetryBackoff:
    """Verify retry logic with exponential backoff (2s, 4s, 8s)."""

    @pytest.mark.asyncio
    async def test_retries_on_network_error(self, tmp_path: Path):
        """Network errors should trigger retries up to MAX_RETRIES."""
        dest = str(tmp_path / "paper.pdf")
        downloader = PdfDownloader()

        with (
            patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get,
            patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep,
        ):
            mock_get.side_effect = httpx.ConnectError("Connection refused")
            result = await downloader.download(
                "https://example.com/paper.pdf", dest, "10.1145/12345"
            )

        assert result.success is False
        assert mock_get.call_count == 3  # MAX_RETRIES = 3

    @pytest.mark.asyncio
    async def test_exponential_backoff_delays(self, tmp_path: Path):
        """Sleep delays should follow exponential backoff: 2s, 4s."""
        dest = str(tmp_path / "paper.pdf")
        downloader = PdfDownloader()

        with (
            patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get,
            patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep,
        ):
            mock_get.side_effect = httpx.TimeoutException("Timeout")
            await downloader.download(
                "https://example.com/paper.pdf", dest, "10.1145/12345"
            )

        # After attempt 1: sleep(2), after attempt 2: sleep(4), no sleep after attempt 3
        assert mock_sleep.call_count == 2
        mock_sleep.assert_any_call(2)   # BACKOFF_BASE ** 1 = 2
        mock_sleep.assert_any_call(4)   # BACKOFF_BASE ** 2 = 4

    @pytest.mark.asyncio
    async def test_retries_on_http_error(self, tmp_path: Path):
        """HTTP 500 errors should trigger retries."""
        dest = str(tmp_path / "paper.pdf")
        downloader = PdfDownloader()

        with (
            patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get,
            patch("asyncio.sleep", new_callable=AsyncMock),
        ):
            mock_get.return_value = httpx.Response(
                status_code=500,
                content=b"Internal Server Error",
                request=httpx.Request("GET", "https://example.com/paper.pdf"),
            )
            result = await downloader.download(
                "https://example.com/paper.pdf", dest, "10.1145/12345"
            )

        assert result.success is False
        assert mock_get.call_count == 3

    @pytest.mark.asyncio
    async def test_success_on_second_attempt(self, tmp_path: Path):
        """If the first attempt fails but the second succeeds, return success."""
        dest = str(tmp_path / "paper.pdf")
        downloader = PdfDownloader()

        with (
            patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get,
            patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep,
        ):
            mock_get.side_effect = [
                httpx.ConnectError("Connection refused"),
                _mock_response(_VALID_PDF_BYTES),
            ]
            result = await downloader.download(
                "https://example.com/paper.pdf", dest, "10.1145/12345"
            )

        assert result.success is True
        assert result.pdf_path == dest
        # Only 1 sleep (after first failure, before second attempt)
        assert mock_sleep.call_count == 1
        mock_sleep.assert_called_with(2)  # BACKOFF_BASE ** 1

    @pytest.mark.asyncio
    async def test_success_on_third_attempt(self, tmp_path: Path):
        """If the first two attempts fail but the third succeeds, return success."""
        dest = str(tmp_path / "paper.pdf")
        downloader = PdfDownloader()

        with (
            patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get,
            patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep,
        ):
            mock_get.side_effect = [
                httpx.TimeoutException("Timeout"),
                httpx.ConnectError("Connection refused"),
                _mock_response(_VALID_PDF_BYTES),
            ]
            result = await downloader.download(
                "https://example.com/paper.pdf", dest, "10.1145/12345"
            )

        assert result.success is True
        assert mock_sleep.call_count == 2
        mock_sleep.assert_any_call(2)
        mock_sleep.assert_any_call(4)

    @pytest.mark.asyncio
    async def test_no_sleep_after_last_attempt(self, tmp_path: Path):
        """There should be no sleep after the final (3rd) failed attempt."""
        dest = str(tmp_path / "paper.pdf")
        downloader = PdfDownloader()

        with (
            patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get,
            patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep,
        ):
            mock_get.side_effect = httpx.ConnectError("Connection refused")
            await downloader.download(
                "https://example.com/paper.pdf", dest, "10.1145/12345"
            )

        # 3 attempts, but only 2 sleeps (between 1→2 and 2→3)
        assert mock_sleep.call_count == 2


# ===========================================================================
# Tests — Failed download recording (Requirement 6.5)
# ===========================================================================


class TestFailedDownloadRecording:
    """Verify that permanently failed downloads are recorded in FailedDownloadStore."""

    @pytest.mark.asyncio
    async def test_failure_recorded_in_store(self, tmp_path: Path):
        """After all retries fail, the failure should be written to the store."""
        dest = str(tmp_path / "paper.pdf")
        failed_store = FailedDownloadStore(tmp_path / "failed.json")
        downloader = PdfDownloader(failed_store=failed_store)

        with (
            patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get,
            patch("asyncio.sleep", new_callable=AsyncMock),
        ):
            mock_get.side_effect = httpx.ConnectError("Connection refused")
            await downloader.download(
                "https://example.com/paper.pdf", dest, "10.1145/12345"
            )

        records = failed_store.load()
        assert len(records) == 1
        assert records[0]["doi"] == "10.1145/12345"
        assert records[0]["url"] == "https://example.com/paper.pdf"
        assert "reason" in records[0]
        assert "timestamp" in records[0]

    @pytest.mark.asyncio
    async def test_failure_reason_contains_error_info(self, tmp_path: Path):
        """The recorded reason should describe the error."""
        dest = str(tmp_path / "paper.pdf")
        failed_store = FailedDownloadStore(tmp_path / "failed.json")
        downloader = PdfDownloader(failed_store=failed_store)

        with (
            patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get,
            patch("asyncio.sleep", new_callable=AsyncMock),
        ):
            mock_get.side_effect = httpx.TimeoutException("Request timed out")
            await downloader.download(
                "https://example.com/paper.pdf", dest, "10.1145/12345"
            )

        records = failed_store.load()
        assert len(records) == 1
        assert "TimeoutException" in records[0]["reason"] or "timed out" in records[0]["reason"].lower()

    @pytest.mark.asyncio
    async def test_no_failure_recorded_on_success(self, tmp_path: Path):
        """Successful downloads should NOT create a failure record."""
        dest = str(tmp_path / "paper.pdf")
        failed_store = FailedDownloadStore(tmp_path / "failed.json")
        downloader = PdfDownloader(failed_store=failed_store)

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(_VALID_PDF_BYTES)
            await downloader.download(
                "https://example.com/paper.pdf", dest, "10.1145/12345"
            )

        records = failed_store.load()
        assert len(records) == 0

    @pytest.mark.asyncio
    async def test_no_failure_recorded_without_store(self, tmp_path: Path):
        """When no FailedDownloadStore is provided, failures are not persisted."""
        dest = str(tmp_path / "paper.pdf")
        downloader = PdfDownloader(failed_store=None)

        with (
            patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get,
            patch("asyncio.sleep", new_callable=AsyncMock),
        ):
            mock_get.side_effect = httpx.ConnectError("Connection refused")
            result = await downloader.download(
                "https://example.com/paper.pdf", dest, "10.1145/12345"
            )

        # Should still return failure, just not persist it
        assert result.success is False

    @pytest.mark.asyncio
    async def test_invalid_pdf_failure_recorded(self, tmp_path: Path):
        """Non-PDF responses should also be recorded as failures."""
        dest = str(tmp_path / "paper.pdf")
        failed_store = FailedDownloadStore(tmp_path / "failed.json")
        downloader = PdfDownloader(failed_store=failed_store)

        with (
            patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get,
            patch("asyncio.sleep", new_callable=AsyncMock),
        ):
            mock_get.return_value = _mock_response(_INVALID_PDF_BYTES)
            await downloader.download(
                "https://example.com/paper.pdf", dest, "10.1145/12345"
            )

        records = failed_store.load()
        assert len(records) == 1
        assert "%PDF" in records[0]["reason"]


# ===========================================================================
# Tests — Edge cases
# ===========================================================================


class TestEdgeCases:
    """Edge cases and boundary conditions."""

    @pytest.mark.asyncio
    async def test_http_403_triggers_retry(self, tmp_path: Path):
        """HTTP 403 Forbidden should trigger retries."""
        dest = str(tmp_path / "paper.pdf")
        downloader = PdfDownloader()

        with (
            patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get,
            patch("asyncio.sleep", new_callable=AsyncMock),
        ):
            mock_get.return_value = httpx.Response(
                status_code=403,
                content=b"Forbidden",
                request=httpx.Request("GET", "https://example.com/paper.pdf"),
            )
            result = await downloader.download(
                "https://example.com/paper.pdf", dest, "10.1145/12345"
            )

        assert result.success is False
        assert mock_get.call_count == 3

    @pytest.mark.asyncio
    async def test_doi_preserved_in_result(self, tmp_path: Path):
        """The DOI should be preserved in both success and failure results."""
        dest = str(tmp_path / "paper.pdf")
        downloader = PdfDownloader()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(_VALID_PDF_BYTES)
            result = await downloader.download(
                "https://example.com/paper.pdf", dest, "10.1000/special-doi/123"
            )

        assert result.doi == "10.1000/special-doi/123"

    @pytest.mark.asyncio
    async def test_follow_redirects(self, tmp_path: Path):
        """The downloader should pass follow_redirects=True to httpx."""
        dest = str(tmp_path / "paper.pdf")
        downloader = PdfDownloader()

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _mock_response(_VALID_PDF_BYTES)
            await downloader.download(
                "https://example.com/paper.pdf", dest, "10.1145/12345"
            )

        call_kwargs = mock_get.call_args
        assert call_kwargs.kwargs.get("follow_redirects") is True
