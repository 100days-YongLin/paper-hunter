"""Core data models for AutoPaper Hunter.

All Pydantic models used across the application are defined or re-exported here.
This module serves as the canonical location for data model definitions.

Requirements: 1.5 (structured paper data), 3.1 (Q-Score), 9.2 (metadata fields)
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, field_validator

# Re-export RateLimitConfig so models.py is the single import point for all models.
from backend.config import RateLimitConfig  # noqa: F401


class PaperStatus(str, Enum):
    """Paper processing status.

    Status transitions:
      - AUTO_DOWNLOAD: Q-Score >= 60, queued for automatic download
      - PENDING_REVIEW: 30 <= Q-Score < 60, awaiting user approval
      - FOLDED: Q-Score < 30, hidden by default
      - DOWNLOADING: PDF download in progress
      - DOWNLOADED: PDF successfully downloaded and verified
      - PAYWALL_LOCKED: no OA link found via Unpaywall or Semantic Scholar
      - FAILED: download failed after all retries
    """

    AUTO_DOWNLOAD = "auto_download"
    PENDING_REVIEW = "pending_review"
    FOLDED = "folded"
    DOWNLOADING = "downloading"
    DOWNLOADED = "downloaded"
    PAYWALL_LOCKED = "paywall_locked"
    FAILED = "failed"


class PaperMetadata(BaseModel):
    """Structured metadata for a single paper (Requirement 1.5).

    Attributes:
        doi: Digital Object Identifier – unique paper ID.
        title: Paper title.
        authors: List of author names.
        year: Publication year.
        venue: Conference or journal name.
        source: Data source identifier, either "dblp" or "crossref".
        abstract: Paper abstract (may be unavailable).
        citation_count: Total citation count (may be unavailable).
    """

    doi: str
    title: str
    authors: List[str]
    year: int
    venue: str
    source: str  # "dblp" | "crossref"
    abstract: Optional[str] = None
    citation_count: Optional[int] = None


class QScoreWeights(BaseModel):
    """Weights for Q-Score calculation (Requirement 3.2).

    Default weights: relevance=0.35, citation=0.25, recency=0.15, venue=0.25.
    The sum of all weights must equal 1.0.
    """

    relevance: float = 0.35
    citation: float = 0.25
    recency: float = 0.15
    venue: float = 0.25

    @field_validator("venue")
    @classmethod
    def weights_must_sum_to_one(cls, v: float, info) -> float:
        """Validate that all four weights sum to 1.0 (with floating-point tolerance)."""
        data = info.data
        total = data.get("relevance", 0.35) + data.get("citation", 0.25) + data.get("recency", 0.15) + v
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"Weights must sum to 1.0, got {total}")
        return v


class QScoreBreakdown(BaseModel):
    """Breakdown of a paper's Q-Score into individual components (Requirement 3.1).

    Each component score is in the range [0, 100].
    ``total`` is the weighted sum, also in [0, 100].
    """

    relevance: float
    citation_normalized: float
    recency: float
    venue: float
    total: float


class RelevanceResult(BaseModel):
    """Result of LLM relevance evaluation for a single paper (Requirement 10.3).

    Attributes:
        doi: The paper's DOI.
        score: Relevance score in [0, 100].
        reason: One-sentence justification from the LLM.
    """

    doi: str
    score: float  # 0-100
    reason: str


class ScoredPaper(BaseModel):
    """A paper with its computed Q-Score and processing status (Requirement 9.2).

    Combines metadata, scoring breakdown, classification status, and optional
    enrichment fields (summary, topic tag, PDF path).
    """

    metadata: PaperMetadata
    qscore: QScoreBreakdown
    status: PaperStatus
    relevance_reason: Optional[str] = None
    summary: Optional[str] = None  # ≤50 character Chinese summary
    topic_tag: Optional[str] = None
    pdf_path: Optional[str] = None
    filename: Optional[str] = None


class FetchTask(BaseModel):
    """A paper-fetching task submitted by the user.

    Attributes:
        id: Unique task identifier.
        venue_key: DBLP conference key (e.g. "conf/chi/chi2024").
        issn: Journal ISSN for Crossref queries.
        keywords: Keyword list for title filtering.
        research_topic: Free-text research direction description for LLM evaluation.
        weights: Q-Score weight configuration.
        created_at: Task creation timestamp.
        status: Task lifecycle status (pending/running/completed/failed).
    """

    id: str
    venue_key: Optional[str] = None
    issn: Optional[str] = None
    keywords: List[str] = []
    research_topic: Optional[str] = None
    weights: QScoreWeights = QScoreWeights()
    created_at: datetime
    status: str = "pending"


class TaskProgress(BaseModel):
    """Real-time progress counters for a running task.

    Broadcast via WebSocket to the Dashboard.
    """

    task_id: str
    discovered: int = 0
    downloading: int = 0
    completed: int = 0
    failed: int = 0
    total: int = 0
    status: str = "running"  # running | fetching | filtering | ranking | downloading | done | error | no_results
    message: str = ""


class Subscription(BaseModel):
    """A user subscription for periodic paper checking (Requirement 8.1).

    Attributes:
        id: Unique subscription identifier.
        venue_key: DBLP conference key.
        issn: Journal ISSN.
        keywords: Keyword list for filtering.
        research_topic: Research direction description.
        cron_expression: Cron schedule expression.
        interval_hours: Simple interval in hours (alternative to cron).
        last_updated: Timestamp of last successful check.
        paper_count: Total papers discovered via this subscription.
    """

    id: str
    venue_key: Optional[str] = None
    issn: Optional[str] = None
    keywords: List[str] = []
    research_topic: Optional[str] = None
    cron_expression: Optional[str] = None
    interval_hours: Optional[int] = None
    last_updated: Optional[datetime] = None
    paper_count: int = 0


class DownloadResult(BaseModel):
    """Outcome of a single PDF download attempt.

    Attributes:
        success: Whether the download succeeded.
        doi: The paper's DOI.
        pdf_path: Local file path on success.
        error: Error description on failure.
    """

    success: bool
    doi: str
    pdf_path: Optional[str] = None
    error: Optional[str] = None


class ResolveResult(BaseModel):
    """Outcome of OA link resolution for a paper.

    Attributes:
        doi: The paper's DOI.
        url: Resolved download URL (None if paywall-locked).
        source: Which resolver found the link ("unpaywall" | "semantic_scholar").
        status: Resolution outcome ("resolved" | "paywall_locked").
    """

    doi: str
    url: Optional[str] = None
    source: Optional[str] = None  # "unpaywall" | "semantic_scholar"
    status: str  # "resolved" | "paywall_locked"
