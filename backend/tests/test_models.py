"""Tests for backend.models — core data models.

Validates model creation, default values, field validation, and enum behaviour
for all Pydantic models defined in backend/models.py.

Requirements: 1.5, 3.1, 9.2
"""

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from backend.models import (
    DownloadResult,
    FetchTask,
    PaperMetadata,
    PaperStatus,
    QScoreBreakdown,
    QScoreWeights,
    RateLimitConfig,
    RelevanceResult,
    ResolveResult,
    ScoredPaper,
    Subscription,
    TaskProgress,
)


# ---------------------------------------------------------------------------
# PaperStatus enum
# ---------------------------------------------------------------------------

class TestPaperStatus:
    """PaperStatus enum values and string representation."""

    def test_all_values_present(self):
        expected = {
            "auto_download",
            "pending_review",
            "folded",
            "downloading",
            "downloaded",
            "paywall_locked",
            "failed",
        }
        assert {s.value for s in PaperStatus} == expected

    def test_string_comparison(self):
        assert PaperStatus.AUTO_DOWNLOAD == "auto_download"
        assert PaperStatus.PAYWALL_LOCKED == "paywall_locked"

    def test_is_str_subclass(self):
        assert isinstance(PaperStatus.FOLDED, str)


# ---------------------------------------------------------------------------
# PaperMetadata
# ---------------------------------------------------------------------------

class TestPaperMetadata:
    """PaperMetadata creation and optional fields."""

    def test_minimal_creation(self):
        paper = PaperMetadata(
            doi="10.1145/12345",
            title="Test Paper",
            authors=["Alice"],
            year=2024,
            venue="CHI",
            source="dblp",
        )
        assert paper.doi == "10.1145/12345"
        assert paper.abstract is None
        assert paper.citation_count is None

    def test_full_creation(self):
        paper = PaperMetadata(
            doi="10.1145/99999",
            title="Full Paper",
            authors=["Alice", "Bob"],
            year=2023,
            venue="UIST",
            source="crossref",
            abstract="An abstract.",
            citation_count=42,
        )
        assert paper.authors == ["Alice", "Bob"]
        assert paper.abstract == "An abstract."
        assert paper.citation_count == 42

    def test_empty_authors_list(self):
        paper = PaperMetadata(
            doi="10.1145/00000",
            title="No Authors",
            authors=[],
            year=2024,
            venue="CHI",
            source="dblp",
        )
        assert paper.authors == []

    def test_missing_required_field_raises(self):
        with pytest.raises(ValidationError):
            PaperMetadata(
                doi="10.1145/12345",
                title="Missing year",
                authors=["Alice"],
                venue="CHI",
                source="dblp",
                # year is missing
            )


# ---------------------------------------------------------------------------
# QScoreWeights
# ---------------------------------------------------------------------------

class TestQScoreWeights:
    """QScoreWeights defaults and validation."""

    def test_defaults_sum_to_one(self):
        w = QScoreWeights()
        total = w.relevance + w.citation + w.recency + w.venue
        assert abs(total - 1.0) < 1e-6

    def test_default_values(self):
        w = QScoreWeights()
        assert w.relevance == 0.35
        assert w.citation == 0.25
        assert w.recency == 0.15
        assert w.venue == 0.25

    def test_custom_weights_valid(self):
        w = QScoreWeights(relevance=0.4, citation=0.3, recency=0.1, venue=0.2)
        assert w.relevance == 0.4
        assert abs(w.relevance + w.citation + w.recency + w.venue - 1.0) < 1e-6

    def test_weights_not_summing_to_one_raises(self):
        with pytest.raises(ValidationError, match="sum to 1.0"):
            QScoreWeights(relevance=0.5, citation=0.5, recency=0.5, venue=0.5)


# ---------------------------------------------------------------------------
# QScoreBreakdown
# ---------------------------------------------------------------------------

class TestQScoreBreakdown:
    """QScoreBreakdown creation."""

    def test_creation(self):
        bd = QScoreBreakdown(
            relevance=85.0,
            citation_normalized=60.0,
            recency=100.0,
            venue=100.0,
            total=85.25,
        )
        assert bd.total == 85.25

    def test_all_zeros(self):
        bd = QScoreBreakdown(
            relevance=0, citation_normalized=0, recency=0, venue=0, total=0
        )
        assert bd.total == 0


# ---------------------------------------------------------------------------
# RelevanceResult
# ---------------------------------------------------------------------------

class TestRelevanceResult:
    """RelevanceResult creation."""

    def test_creation(self):
        r = RelevanceResult(doi="10.1145/12345", score=78.5, reason="Highly relevant")
        assert r.score == 78.5
        assert r.reason == "Highly relevant"

    def test_missing_reason_raises(self):
        with pytest.raises(ValidationError):
            RelevanceResult(doi="10.1145/12345", score=50)


# ---------------------------------------------------------------------------
# ScoredPaper
# ---------------------------------------------------------------------------

class TestScoredPaper:
    """ScoredPaper creation with nested models and optional fields."""

    @pytest.fixture()
    def sample_metadata(self):
        return PaperMetadata(
            doi="10.1145/12345",
            title="Test",
            authors=["Alice"],
            year=2024,
            venue="CHI",
            source="dblp",
        )

    @pytest.fixture()
    def sample_breakdown(self):
        return QScoreBreakdown(
            relevance=80, citation_normalized=60, recency=100, venue=100, total=82.5
        )

    def test_minimal_creation(self, sample_metadata, sample_breakdown):
        sp = ScoredPaper(
            metadata=sample_metadata,
            qscore=sample_breakdown,
            status=PaperStatus.AUTO_DOWNLOAD,
        )
        assert sp.status == PaperStatus.AUTO_DOWNLOAD
        assert sp.summary is None
        assert sp.topic_tag is None
        assert sp.pdf_path is None
        assert sp.filename is None
        assert sp.relevance_reason is None

    def test_full_creation(self, sample_metadata, sample_breakdown):
        sp = ScoredPaper(
            metadata=sample_metadata,
            qscore=sample_breakdown,
            status=PaperStatus.DOWNLOADED,
            relevance_reason="Directly related to LLM design",
            summary="本文提出了一种基于LLM的设计辅助框架",
            topic_tag="方法类",
            pdf_path="papers/test.pdf",
            filename="test.pdf",
        )
        assert sp.summary == "本文提出了一种基于LLM的设计辅助框架"
        assert sp.topic_tag == "方法类"

    def test_status_from_string(self, sample_metadata, sample_breakdown):
        sp = ScoredPaper(
            metadata=sample_metadata,
            qscore=sample_breakdown,
            status="pending_review",
        )
        assert sp.status == PaperStatus.PENDING_REVIEW


# ---------------------------------------------------------------------------
# FetchTask
# ---------------------------------------------------------------------------

class TestFetchTask:
    """FetchTask creation and defaults."""

    def test_minimal_creation(self):
        now = datetime.now(tz=timezone.utc)
        task = FetchTask(id="task-001", created_at=now)
        assert task.id == "task-001"
        assert task.venue_key is None
        assert task.issn is None
        assert task.keywords == []
        assert task.research_topic is None
        assert isinstance(task.weights, QScoreWeights)
        assert task.status == "pending"

    def test_full_creation(self):
        now = datetime.now(tz=timezone.utc)
        task = FetchTask(
            id="task-002",
            venue_key="conf/chi/chi2024",
            issn=None,
            keywords=["LLM", "design"],
            research_topic="LLM-assisted design tools",
            created_at=now,
            status="running",
        )
        assert task.venue_key == "conf/chi/chi2024"
        assert task.keywords == ["LLM", "design"]
        assert task.status == "running"

    def test_default_weights_embedded(self):
        task = FetchTask(id="t", created_at=datetime.now(tz=timezone.utc))
        assert task.weights.relevance == 0.35


# ---------------------------------------------------------------------------
# TaskProgress
# ---------------------------------------------------------------------------

class TestTaskProgress:
    """TaskProgress creation and defaults."""

    def test_defaults(self):
        tp = TaskProgress(task_id="task-001")
        assert tp.discovered == 0
        assert tp.downloading == 0
        assert tp.completed == 0
        assert tp.failed == 0
        assert tp.total == 0

    def test_custom_values(self):
        tp = TaskProgress(
            task_id="task-001",
            discovered=50,
            downloading=5,
            completed=40,
            failed=3,
            total=50,
        )
        assert tp.discovered == 50
        assert tp.total == 50


# ---------------------------------------------------------------------------
# Subscription
# ---------------------------------------------------------------------------

class TestSubscription:
    """Subscription creation and defaults."""

    def test_minimal_creation(self):
        sub = Subscription(id="sub-001")
        assert sub.venue_key is None
        assert sub.issn is None
        assert sub.keywords == []
        assert sub.cron_expression is None
        assert sub.interval_hours is None
        assert sub.last_updated is None
        assert sub.paper_count == 0

    def test_full_creation(self):
        now = datetime.now(tz=timezone.utc)
        sub = Subscription(
            id="sub-002",
            venue_key="conf/uist/uist2024",
            keywords=["tangible", "haptic"],
            research_topic="Tangible interaction",
            cron_expression="0 8 * * 1",
            interval_hours=24,
            last_updated=now,
            paper_count=120,
        )
        assert sub.paper_count == 120
        assert sub.cron_expression == "0 8 * * 1"


# ---------------------------------------------------------------------------
# DownloadResult
# ---------------------------------------------------------------------------

class TestDownloadResult:
    """DownloadResult creation for success and failure cases."""

    def test_success(self):
        dr = DownloadResult(
            success=True,
            doi="10.1145/12345",
            pdf_path="papers/test.pdf",
        )
        assert dr.success is True
        assert dr.error is None

    def test_failure(self):
        dr = DownloadResult(
            success=False,
            doi="10.1145/12345",
            error="HTTP 403 Forbidden",
        )
        assert dr.success is False
        assert dr.pdf_path is None
        assert dr.error == "HTTP 403 Forbidden"


# ---------------------------------------------------------------------------
# ResolveResult
# ---------------------------------------------------------------------------

class TestResolveResult:
    """ResolveResult creation for resolved and paywall-locked cases."""

    def test_resolved(self):
        rr = ResolveResult(
            doi="10.1145/12345",
            url="https://example.com/paper.pdf",
            source="unpaywall",
            status="resolved",
        )
        assert rr.source == "unpaywall"
        assert rr.status == "resolved"

    def test_paywall_locked(self):
        rr = ResolveResult(
            doi="10.1145/12345",
            status="paywall_locked",
        )
        assert rr.url is None
        assert rr.source is None
        assert rr.status == "paywall_locked"


# ---------------------------------------------------------------------------
# RateLimitConfig (re-exported from config)
# ---------------------------------------------------------------------------

class TestRateLimitConfigReExport:
    """Verify RateLimitConfig is importable from models.py."""

    def test_importable_from_models(self):
        cfg = RateLimitConfig()
        assert cfg.dblp_interval_seconds == 1.0
        assert cfg.pdf_max_concurrent == 5

    def test_custom_values(self):
        cfg = RateLimitConfig(
            dblp_interval_seconds=2.5,
            unpaywall_max_concurrent=5,
        )
        assert cfg.dblp_interval_seconds == 2.5
        assert cfg.unpaywall_max_concurrent == 5
