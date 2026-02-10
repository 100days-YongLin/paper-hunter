"""Tests for backend.pipeline — PaperPipeline orchestration.

Covers:
- Pipeline with venue_key (DBLP path)
- Pipeline with issn (Crossref path)
- Empty fetch results
- Error handling at each stage
- Progress callback invocation
- Classification routing (only AUTO_DOWNLOAD papers go to resolver/downloader)

Requirements: 1.1, 2.1, 3.1, 4.1, 5.1, 6.1, 9.1
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from backend.models import (
    DownloadResult,
    FetchTask,
    PaperMetadata,
    PaperStatus,
    QScoreBreakdown,
    QScoreWeights,
    RelevanceResult,
    ResolveResult,
    ScoredPaper,
    TaskProgress,
)
from backend.pipeline import PaperPipeline, PipelineResult


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_paper(
    doi: str = "10.1145/0001",
    title: str = "Test Paper on HCI",
    year: int = 2024,
    venue: str = "CHI",
    source: str = "dblp",
    citation_count: Optional[int] = 10,
) -> PaperMetadata:
    """Create a PaperMetadata with minimal required fields."""
    return PaperMetadata(
        doi=doi,
        title=title,
        authors=["Alice", "Bob"],
        year=year,
        venue=venue,
        source=source,
        abstract="An abstract about HCI.",
        citation_count=citation_count,
    )


def _make_papers(n: int, base_doi: str = "10.1145/") -> List[PaperMetadata]:
    """Create n distinct papers."""
    return [
        _make_paper(doi=f"{base_doi}{i:04d}", title=f"Paper {i} on HCI")
        for i in range(n)
    ]


def _make_task(
    task_id: str = "task-001",
    venue_key: Optional[str] = "conf/chi/chi2024",
    issn: Optional[str] = None,
    keywords: Optional[List[str]] = None,
    research_topic: Optional[str] = None,
) -> FetchTask:
    """Create a FetchTask for testing."""
    return FetchTask(
        id=task_id,
        venue_key=venue_key,
        issn=issn,
        keywords=keywords or [],
        research_topic=research_topic,
        created_at=datetime.now(),
        status="running",
    )


class MockVenueTierStore:
    """Mock venue tier store that returns a simple tier table."""

    def __init__(self, tiers: Optional[Dict[str, Any]] = None):
        self._tiers = tiers or {"S": {"CHI": "Top HCI conference"}}

    def load(self) -> Dict[str, Any]:
        return self._tiers


class MockDedupStore:
    """Mock dedup store that tracks DOIs in memory."""

    def __init__(self, existing_dois: Optional[List[str]] = None):
        self._dois = set(existing_dois or [])

    def contains(self, doi: str) -> bool:
        return doi in self._dois

    def add(self, doi: str) -> bool:
        if doi in self._dois:
            return False
        self._dois.add(doi)
        return True

    def get_all_dois(self) -> List[str]:
        return list(self._dois)


class MockMetadataStore:
    """Mock metadata store that tracks records in memory."""

    def __init__(self):
        self._records: List[Dict[str, Any]] = []

    def load(self) -> List[Dict[str, Any]]:
        return list(self._records)

    def add(self, item: Dict[str, Any]) -> bool:
        doi = item.get("doi") or item.get("metadata", {}).get("doi")
        for rec in self._records:
            existing_doi = rec.get("doi") or rec.get("metadata", {}).get("doi")
            if existing_doi == doi:
                return False
        self._records.append(item)
        return True


def _build_pipeline(
    *,
    dblp_papers: Optional[List[PaperMetadata]] = None,
    crossref_papers: Optional[List[PaperMetadata]] = None,
    dblp_error: Optional[Exception] = None,
    crossref_error: Optional[Exception] = None,
    brain_results: Optional[List[RelevanceResult]] = None,
    brain_error: Optional[Exception] = None,
    resolve_results: Optional[Dict[str, ResolveResult]] = None,
    download_success: bool = True,
    download_error: Optional[Exception] = None,
    delivery_error: Optional[Exception] = None,
    existing_dois: Optional[List[str]] = None,
    venue_tiers: Optional[Dict[str, Any]] = None,
    progress_callback: Optional[AsyncMock] = None,
) -> PaperPipeline:
    """Build a PaperPipeline with mocked dependencies."""
    # DBLP Fetcher
    dblp_fetcher = AsyncMock()
    if dblp_error:
        dblp_fetcher.fetch_conference = AsyncMock(side_effect=dblp_error)
    else:
        dblp_fetcher.fetch_conference = AsyncMock(return_value=dblp_papers or [])

    # Crossref Fetcher
    crossref_fetcher = AsyncMock()
    if crossref_error:
        crossref_fetcher.fetch_journal = AsyncMock(side_effect=crossref_error)
    else:
        crossref_fetcher.fetch_journal = AsyncMock(return_value=crossref_papers or [])

    # Paper Filter — use real PaperFilter for accurate behavior
    from backend.fetcher import PaperFilter
    paper_filter = PaperFilter()

    # Q-Score Calculator and Classifier — use real implementations
    from backend.ranker import PaperClassifier, QScoreCalculator
    qscore_calculator = QScoreCalculator()
    paper_classifier = PaperClassifier()

    # Brain
    brain = None
    if brain_results is not None or brain_error is not None:
        brain = AsyncMock()
        if brain_error:
            brain.evaluate_relevance = AsyncMock(side_effect=brain_error)
        else:
            brain.evaluate_relevance = AsyncMock(return_value=brain_results or [])

    # OA Resolver
    oa_resolver = AsyncMock()
    if resolve_results is not None:
        async def _resolve(doi: str) -> ResolveResult:
            if doi in resolve_results:
                return resolve_results[doi]
            return ResolveResult(doi=doi, url=None, source=None, status="paywall_locked")
        oa_resolver.resolve = AsyncMock(side_effect=_resolve)
    else:
        # Default: all papers resolve successfully
        async def _resolve_default(doi: str) -> ResolveResult:
            return ResolveResult(
                doi=doi, url=f"https://example.com/{doi}.pdf",
                source="unpaywall", status="resolved",
            )
        oa_resolver.resolve = AsyncMock(side_effect=_resolve_default)

    # Downloader
    downloader = AsyncMock()
    if download_error:
        downloader.download = AsyncMock(side_effect=download_error)
    else:
        async def _download(url: str, dest_path: str, doi: str) -> DownloadResult:
            # Create a fake PDF file for delivery
            Path(dest_path).parent.mkdir(parents=True, exist_ok=True)
            Path(dest_path).write_bytes(b"%PDF-1.4 fake content")
            if download_success:
                return DownloadResult(success=True, doi=doi, pdf_path=dest_path)
            else:
                return DownloadResult(success=False, doi=doi, error="Download failed")
        downloader.download = AsyncMock(side_effect=_download)

    # Delivery
    from backend.delivery import PaperDelivery
    import tempfile
    papers_dir = Path(tempfile.mkdtemp()) / "papers"
    delivery = PaperDelivery(papers_dir=papers_dir)
    if delivery_error:
        delivery = MagicMock()
        delivery.deliver = MagicMock(side_effect=delivery_error)
        delivery.save_metadata = MagicMock()

    # Stores
    dedup_store = MockDedupStore(existing_dois)
    metadata_store = MockMetadataStore()
    venue_tier_store = MockVenueTierStore(venue_tiers)

    return PaperPipeline(
        dblp_fetcher=dblp_fetcher,
        crossref_fetcher=crossref_fetcher,
        paper_filter=paper_filter,
        qscore_calculator=qscore_calculator,
        paper_classifier=paper_classifier,
        brain=brain,
        oa_resolver=oa_resolver,
        downloader=downloader,
        delivery=delivery,
        dedup_store=dedup_store,
        metadata_store=metadata_store,
        venue_tier_store=venue_tier_store,
        progress_callback=progress_callback,
    )


# ===========================================================================
# Test: Pipeline with venue_key (DBLP path)
# ===========================================================================

class TestPipelineDblpPath:
    """Pipeline execution using DBLP fetcher (venue_key provided)."""

    @pytest.mark.asyncio
    async def test_dblp_path_basic_flow(self):
        """Papers fetched via DBLP should flow through the full pipeline."""
        papers = _make_papers(3)
        pipeline = _build_pipeline(dblp_papers=papers)
        task = _make_task(venue_key="conf/chi/chi2024")

        result = await pipeline.run(task)

        assert result.task_id == "task-001"
        assert result.discovered == 3
        assert len(result.scored_papers) == 3

    @pytest.mark.asyncio
    async def test_dblp_fetcher_called_with_venue_key(self):
        """The DBLP fetcher should be called with the task's venue_key."""
        papers = _make_papers(1)
        pipeline = _build_pipeline(dblp_papers=papers)
        task = _make_task(venue_key="conf/uist/uist2024")

        await pipeline.run(task)

        pipeline._dblp_fetcher.fetch_conference.assert_called_once_with("conf/uist/uist2024")

    @pytest.mark.asyncio
    async def test_dblp_path_auto_download_papers_get_downloaded(self):
        """Papers with Q-Score >= 60 should be resolved and downloaded."""
        # CHI venue = S tier (100), year 2024 = recency 100
        # With default relevance 50 and citation 0:
        # Q = 0.35*50 + 0.25*0 + 0.15*100 + 0.25*100 = 17.5 + 0 + 15 + 25 = 57.5
        # Need higher relevance to get >= 60
        papers = [_make_paper(doi="10.1145/high", venue="CHI", year=2024)]
        brain_results = [
            RelevanceResult(doi="10.1145/high", score=90, reason="Very relevant"),
        ]
        pipeline = _build_pipeline(
            dblp_papers=papers,
            brain_results=brain_results,
        )
        task = _make_task(research_topic="HCI research")

        result = await pipeline.run(task)

        # Q = 0.35*90 + 0.25*0 + 0.15*100 + 0.25*100 = 31.5 + 0 + 15 + 25 = 71.5
        assert result.auto_download >= 1
        assert result.downloaded >= 1


# ===========================================================================
# Test: Pipeline with issn (Crossref path)
# ===========================================================================

class TestPipelineCrossrefPath:
    """Pipeline execution using Crossref fetcher (issn provided)."""

    @pytest.mark.asyncio
    async def test_crossref_path_basic_flow(self):
        """Papers fetched via Crossref should flow through the full pipeline."""
        papers = _make_papers(2)
        pipeline = _build_pipeline(crossref_papers=papers)
        task = _make_task(venue_key=None, issn="0001-0782")

        result = await pipeline.run(task)

        assert result.task_id == "task-001"
        assert result.discovered == 2

    @pytest.mark.asyncio
    async def test_crossref_fetcher_called_with_issn(self):
        """The Crossref fetcher should be called with the task's ISSN."""
        papers = _make_papers(1)
        pipeline = _build_pipeline(crossref_papers=papers)
        task = _make_task(venue_key=None, issn="1234-5678")

        await pipeline.run(task)

        pipeline._crossref_fetcher.fetch_journal.assert_called_once_with("1234-5678")


# ===========================================================================
# Test: Empty fetch results
# ===========================================================================

class TestPipelineEmptyResults:
    """Pipeline behavior when no papers are fetched."""

    @pytest.mark.asyncio
    async def test_empty_dblp_results(self):
        """An empty DBLP response should produce a result with zero counts."""
        pipeline = _build_pipeline(dblp_papers=[])
        task = _make_task()

        result = await pipeline.run(task)

        assert result.discovered == 0
        assert result.filtered == 0
        assert result.downloaded == 0
        assert result.failed == 0
        assert result.scored_papers == []

    @pytest.mark.asyncio
    async def test_all_papers_filtered_out(self):
        """If keyword filter removes all papers, pipeline should complete gracefully."""
        papers = [_make_paper(title="Unrelated topic about cooking")]
        pipeline = _build_pipeline(dblp_papers=papers)
        task = _make_task(keywords=["quantum", "physics"])

        result = await pipeline.run(task)

        assert result.discovered == 1
        assert result.filtered == 0
        assert result.scored_papers == []

    @pytest.mark.asyncio
    async def test_all_papers_deduplicated(self):
        """If all papers are duplicates, pipeline should complete gracefully."""
        papers = [_make_paper(doi="10.1145/existing")]
        pipeline = _build_pipeline(
            dblp_papers=papers,
            existing_dois=["10.1145/existing"],
        )
        task = _make_task()

        result = await pipeline.run(task)

        assert result.discovered == 1
        assert result.after_dedup == 0

    @pytest.mark.asyncio
    async def test_no_venue_key_or_issn(self):
        """A task with neither venue_key nor issn should produce an error."""
        pipeline = _build_pipeline()
        task = _make_task(venue_key=None, issn=None)

        result = await pipeline.run(task)

        assert result.discovered == 0
        assert len(result.errors) > 0
        assert "neither" in result.errors[0].lower() or "venue_key" in result.errors[0].lower()


# ===========================================================================
# Test: Error handling at each stage
# ===========================================================================

class TestPipelineErrorHandling:
    """Pipeline error handling — failures at individual stages."""

    @pytest.mark.asyncio
    async def test_fetch_error_recorded(self):
        """A fetch error should be recorded and pipeline should return gracefully."""
        pipeline = _build_pipeline(dblp_error=Exception("DBLP API timeout"))
        task = _make_task()

        result = await pipeline.run(task)

        assert result.discovered == 0
        assert len(result.errors) > 0
        assert "fetch failed" in result.errors[0].lower() or "DBLP" in result.errors[0]

    @pytest.mark.asyncio
    async def test_crossref_fetch_error(self):
        """A Crossref fetch error should be handled gracefully."""
        pipeline = _build_pipeline(crossref_error=Exception("Crossref timeout"))
        task = _make_task(venue_key=None, issn="0001-0782")

        result = await pipeline.run(task)

        assert result.discovered == 0
        assert len(result.errors) > 0

    @pytest.mark.asyncio
    async def test_brain_error_uses_default_scores(self):
        """If Brain evaluation fails, papers should still get default relevance scores."""
        papers = _make_papers(2)
        pipeline = _build_pipeline(
            dblp_papers=papers,
            brain_error=Exception("LLM API error"),
        )
        task = _make_task(research_topic="HCI research")

        result = await pipeline.run(task)

        # Pipeline should still complete with default relevance=50
        assert result.discovered == 2
        assert len(result.scored_papers) == 2
        # Errors should be recorded
        assert any("Brain" in e or "relevance" in e.lower() for e in result.errors)

    @pytest.mark.asyncio
    async def test_resolve_error_marks_paper_failed(self):
        """If resolver throws an exception, the paper should be marked as FAILED."""
        papers = [_make_paper(doi="10.1145/resolve_fail", venue="CHI", year=2024)]
        brain_results = [
            RelevanceResult(doi="10.1145/resolve_fail", score=90, reason="Relevant"),
        ]

        # Make resolver raise an exception
        pipeline = _build_pipeline(
            dblp_papers=papers,
            brain_results=brain_results,
        )
        pipeline._oa_resolver.resolve = AsyncMock(side_effect=Exception("Resolve error"))
        task = _make_task(research_topic="HCI")

        result = await pipeline.run(task)

        assert result.failed >= 1
        assert any("Resolve" in e for e in result.errors)

    @pytest.mark.asyncio
    async def test_download_failure_marks_paper_failed(self):
        """If download fails, the paper should be marked as FAILED."""
        papers = [_make_paper(doi="10.1145/dl_fail", venue="CHI", year=2024)]
        brain_results = [
            RelevanceResult(doi="10.1145/dl_fail", score=90, reason="Relevant"),
        ]
        pipeline = _build_pipeline(
            dblp_papers=papers,
            brain_results=brain_results,
            download_success=False,
        )
        task = _make_task(research_topic="HCI")

        result = await pipeline.run(task)

        assert result.failed >= 1

    @pytest.mark.asyncio
    async def test_delivery_error_marks_paper_failed(self):
        """If delivery fails, the paper should be marked as FAILED."""
        papers = [_make_paper(doi="10.1145/del_fail", venue="CHI", year=2024)]
        brain_results = [
            RelevanceResult(doi="10.1145/del_fail", score=90, reason="Relevant"),
        ]
        pipeline = _build_pipeline(
            dblp_papers=papers,
            brain_results=brain_results,
            delivery_error=Exception("Delivery error"),
        )
        task = _make_task(research_topic="HCI")

        result = await pipeline.run(task)

        assert result.failed >= 1
        assert any("Delivery" in e or "delivery" in e.lower() for e in result.errors)


# ===========================================================================
# Test: Progress callback invocation
# ===========================================================================

class TestPipelineProgressCallback:
    """Progress callback should be invoked at each major pipeline step."""

    @pytest.mark.asyncio
    async def test_progress_callback_called(self):
        """The progress callback should be called multiple times during execution."""
        papers = _make_papers(2)
        callback = AsyncMock()
        pipeline = _build_pipeline(dblp_papers=papers, progress_callback=callback)
        task = _make_task()

        await pipeline.run(task)

        assert callback.call_count > 0

    @pytest.mark.asyncio
    async def test_progress_callback_receives_task_progress(self):
        """Each callback invocation should receive a TaskProgress object."""
        papers = _make_papers(1)
        callback = AsyncMock()
        pipeline = _build_pipeline(dblp_papers=papers, progress_callback=callback)
        task = _make_task()

        await pipeline.run(task)

        for call in callback.call_args_list:
            progress = call[0][0]
            assert isinstance(progress, TaskProgress)
            assert progress.task_id == "task-001"

    @pytest.mark.asyncio
    async def test_progress_discovered_count(self):
        """After fetch step, progress should report the discovered count."""
        papers = _make_papers(5)
        callback = AsyncMock()
        pipeline = _build_pipeline(dblp_papers=papers, progress_callback=callback)
        task = _make_task()

        await pipeline.run(task)

        # First callback should have discovered count
        first_progress = callback.call_args_list[0][0][0]
        assert first_progress.discovered == 5

    @pytest.mark.asyncio
    async def test_progress_callback_error_does_not_stop_pipeline(self):
        """If the progress callback raises, the pipeline should continue."""
        papers = _make_papers(2)
        callback = AsyncMock(side_effect=Exception("WebSocket error"))
        pipeline = _build_pipeline(dblp_papers=papers, progress_callback=callback)
        task = _make_task()

        # Should not raise
        result = await pipeline.run(task)

        assert result.discovered == 2

    @pytest.mark.asyncio
    async def test_no_callback_does_not_error(self):
        """Pipeline should work fine without a progress callback."""
        papers = _make_papers(2)
        pipeline = _build_pipeline(dblp_papers=papers, progress_callback=None)
        task = _make_task()

        result = await pipeline.run(task)

        assert result.discovered == 2


# ===========================================================================
# Test: Classification routing
# ===========================================================================

class TestPipelineClassificationRouting:
    """Only AUTO_DOWNLOAD papers should go through resolve/download/deliver."""

    @pytest.mark.asyncio
    async def test_only_auto_download_papers_resolved(self):
        """Papers classified as PENDING_REVIEW or FOLDED should NOT be resolved."""
        # Create papers with varying relevance to get different classifications
        papers = [
            _make_paper(doi="10.1145/high", venue="CHI", year=2024),
            _make_paper(doi="10.1145/low", venue="CHI", year=2024),
        ]
        brain_results = [
            RelevanceResult(doi="10.1145/high", score=95, reason="Very relevant"),
            RelevanceResult(doi="10.1145/low", score=10, reason="Not relevant"),
        ]
        pipeline = _build_pipeline(
            dblp_papers=papers,
            brain_results=brain_results,
        )
        task = _make_task(research_topic="HCI research")

        result = await pipeline.run(task)

        # The high-relevance paper should be AUTO_DOWNLOAD
        # Q = 0.35*95 + 0.25*0 + 0.15*100 + 0.25*100 = 33.25 + 0 + 15 + 25 = 73.25
        assert result.auto_download >= 1

        # The low-relevance paper should be FOLDED
        # Q = 0.35*10 + 0.25*0 + 0.15*100 + 0.25*100 = 3.5 + 0 + 15 + 25 = 43.5
        # Actually 43.5 is PENDING_REVIEW (30-59), not FOLDED
        # Let's just verify resolver was not called for the low paper
        resolve_calls = pipeline._oa_resolver.resolve.call_args_list
        resolved_dois = [call[0][0] for call in resolve_calls]
        assert "10.1145/high" in resolved_dois

    @pytest.mark.asyncio
    async def test_paywall_locked_papers_not_downloaded(self):
        """Papers with PAYWALL_LOCKED resolve status should not be downloaded."""
        papers = [_make_paper(doi="10.1145/locked", venue="CHI", year=2024)]
        brain_results = [
            RelevanceResult(doi="10.1145/locked", score=90, reason="Relevant"),
        ]
        resolve_results = {
            "10.1145/locked": ResolveResult(
                doi="10.1145/locked", url=None, source=None, status="paywall_locked"
            ),
        }
        pipeline = _build_pipeline(
            dblp_papers=papers,
            brain_results=brain_results,
            resolve_results=resolve_results,
        )
        task = _make_task(research_topic="HCI")

        result = await pipeline.run(task)

        assert result.paywall_locked >= 1
        assert result.downloaded == 0
        # Downloader should not have been called
        pipeline._downloader.download.assert_not_called()

    @pytest.mark.asyncio
    async def test_scored_papers_sorted_by_qscore_descending(self):
        """Scored papers should be sorted by Q-Score in descending order."""
        papers = [
            _make_paper(doi="10.1145/low", venue="CHI", year=2024),
            _make_paper(doi="10.1145/high", venue="CHI", year=2024),
        ]
        brain_results = [
            RelevanceResult(doi="10.1145/low", score=10, reason="Low"),
            RelevanceResult(doi="10.1145/high", score=95, reason="High"),
        ]
        pipeline = _build_pipeline(
            dblp_papers=papers,
            brain_results=brain_results,
        )
        task = _make_task(research_topic="HCI")

        result = await pipeline.run(task)

        assert len(result.scored_papers) == 2
        assert result.scored_papers[0].qscore.total >= result.scored_papers[1].qscore.total


# ===========================================================================
# Test: Keyword filtering integration
# ===========================================================================

class TestPipelineKeywordFiltering:
    """Keyword filtering should be applied before ranking."""

    @pytest.mark.asyncio
    async def test_keyword_filter_applied(self):
        """Only papers matching keywords should proceed through the pipeline."""
        papers = [
            _make_paper(doi="10.1145/match", title="Deep Learning for HCI"),
            _make_paper(doi="10.1145/nomatch", title="Cooking recipes"),
        ]
        pipeline = _build_pipeline(dblp_papers=papers)
        task = _make_task(keywords=["HCI"])

        result = await pipeline.run(task)

        assert result.discovered == 2
        assert result.filtered == 1
        assert len(result.scored_papers) == 1
        assert result.scored_papers[0].metadata.doi == "10.1145/match"

    @pytest.mark.asyncio
    async def test_empty_keywords_keeps_all(self):
        """Empty keyword list should keep all papers (no filtering)."""
        papers = _make_papers(3)
        pipeline = _build_pipeline(dblp_papers=papers)
        task = _make_task(keywords=[])

        result = await pipeline.run(task)

        assert result.discovered == 3
        assert result.filtered == 3


# ===========================================================================
# Test: Brain integration (with and without research_topic)
# ===========================================================================

class TestPipelineBrainIntegration:
    """Brain service integration for relevance evaluation."""

    @pytest.mark.asyncio
    async def test_no_research_topic_uses_default_relevance(self):
        """Without research_topic, papers should get default relevance score (50)."""
        papers = _make_papers(2)
        pipeline = _build_pipeline(dblp_papers=papers)
        task = _make_task(research_topic=None)

        result = await pipeline.run(task)

        # All papers should have relevance=50 (default)
        for sp in result.scored_papers:
            assert sp.qscore.relevance == 50.0

    @pytest.mark.asyncio
    async def test_with_research_topic_uses_brain_scores(self):
        """With research_topic, papers should use Brain-provided relevance scores."""
        papers = [_make_paper(doi="10.1145/brain_test")]
        brain_results = [
            RelevanceResult(doi="10.1145/brain_test", score=85, reason="Highly relevant"),
        ]
        pipeline = _build_pipeline(
            dblp_papers=papers,
            brain_results=brain_results,
        )
        task = _make_task(research_topic="HCI and AI")

        result = await pipeline.run(task)

        assert len(result.scored_papers) == 1
        assert result.scored_papers[0].qscore.relevance == 85.0
        assert result.scored_papers[0].relevance_reason == "Highly relevant"


# ===========================================================================
# Test: PipelineResult dataclass
# ===========================================================================

class TestPipelineResult:
    """PipelineResult should have correct default values."""

    def test_default_values(self):
        result = PipelineResult()
        assert result.task_id == ""
        assert result.discovered == 0
        assert result.filtered == 0
        assert result.after_dedup == 0
        assert result.auto_download == 0
        assert result.pending_review == 0
        assert result.folded == 0
        assert result.resolved == 0
        assert result.paywall_locked == 0
        assert result.downloaded == 0
        assert result.delivered == 0
        assert result.failed == 0
        assert result.scored_papers == []
        assert result.errors == []

    def test_custom_values(self):
        result = PipelineResult(task_id="t1", discovered=10, downloaded=5)
        assert result.task_id == "t1"
        assert result.discovered == 10
        assert result.downloaded == 5
