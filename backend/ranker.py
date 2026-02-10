"""Ranker module for AutoPaper Hunter — Q-Score calculation and paper classification.

Implements the Q-Score formula:
    Q-Score = W1×relevance + W2×normalized_citation + W3×recency + W4×venue

Components:
- QScoreCalculator: computes individual score components and the weighted total
- PaperClassifier: classifies papers by Q-Score thresholds and sorts by score

Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.7, 4.1, 4.2, 4.3, 4.4
"""

from __future__ import annotations

from datetime import datetime
from typing import Dict, List

from backend.models import (
    PaperMetadata,
    PaperStatus,
    QScoreWeights,
    ScoredPaper,
)


class QScoreCalculator:
    """Calculate Q-Score for papers using weighted component scores.

    Attributes:
        weights: QScoreWeights instance (default W1=0.35, W2=0.25, W3=0.15, W4=0.25).
    """

    # Recency mapping: year_diff → score  (Requirement 3.3)
    _RECENCY_MAP: Dict[int, float] = {
        0: 100.0,
        1: 80.0,
        2: 60.0,
        3: 40.0,
        4: 20.0,
    }
    _RECENCY_OLD: float = 10.0  # 5 years or older

    # Venue tier → score mapping  (Requirement 3.4)
    _VENUE_SCORE_MAP: Dict[str, float] = {
        "S": 100.0,
        "A": 75.0,
        "B": 50.0,
        "C": 25.0,
    }
    _VENUE_UNKNOWN: float = 10.0

    def __init__(self, weights: QScoreWeights | None = None) -> None:
        self.weights = weights or QScoreWeights()

    # ------------------------------------------------------------------
    # Recency  (Requirement 3.3)
    # ------------------------------------------------------------------

    def calculate_recency(self, year: int, current_year: int) -> float:
        """Return a recency score based on how old the paper is.

        Mapping (Requirement 3.3):
            current year  → 100
            1 year ago    → 80
            2 years ago   → 60
            3 years ago   → 40
            4 years ago   → 20
            5+ years ago  → 10

        If *year* is in the future relative to *current_year*, it is treated
        as the current year (diff clamped to >= 0).
        """
        diff = max(current_year - year, 0)
        return self._RECENCY_MAP.get(diff, self._RECENCY_OLD)

    # ------------------------------------------------------------------
    # Venue score  (Requirement 3.4)
    # ------------------------------------------------------------------

    def calculate_venue_score(self, venue: str, tier_table: Dict[str, float | str] | None = None) -> float:
        """Return a venue tier score.

        *tier_table* maps venue names to tier letters (S/A/B/C).
        If *tier_table* is ``None`` or the venue is not found, returns 10 (Unknown).

        Score mapping (Requirement 3.4):
            S → 100, A → 75, B → 50, C → 25, Unknown → 10
        """
        if tier_table is None:
            return self._VENUE_UNKNOWN

        # tier_table can be:
        #   {"CHI": "S", "DIS": "A", ...}  — flat venue→tier
        #   {"S": {"CHI": ...}, "A": {...}} — nested tier→venues (venue_tiers.json format)
        # We support both formats.

        venue_lower = venue.lower().strip()

        # Check flat format first: {venue_name: tier_letter}
        for key, value in tier_table.items():
            if key.lower().strip() == venue_lower:
                if isinstance(value, str) and value.upper() in self._VENUE_SCORE_MAP:
                    return self._VENUE_SCORE_MAP[value.upper()]

        # Check nested format: {tier: {venue: description, ...}}
        for tier_letter, venues in tier_table.items():
            if tier_letter.upper() in self._VENUE_SCORE_MAP and isinstance(venues, dict):
                for v_name in venues:
                    if v_name.lower().strip() == venue_lower:
                        return self._VENUE_SCORE_MAP[tier_letter.upper()]

        return self._VENUE_UNKNOWN

    # ------------------------------------------------------------------
    # Citation normalisation  (Requirement 3.5)
    # ------------------------------------------------------------------

    def normalize_citations(self, papers: List[PaperMetadata]) -> Dict[str, float]:
        """Compute per-paper annual citation rate and min-max normalise to [0, 100].

        Steps:
        1. For each paper compute *annual_citations* = citation_count / max(years_since_pub, 1).
           Papers with ``citation_count is None`` are treated as 0 citations.
        2. Apply min-max normalisation across the batch so that the minimum
           maps to 0 and the maximum maps to 100.
        3. If all annual rates are equal (including the single-paper case),
           every paper receives a score of 0.

        Returns a dict mapping DOI → normalised score in [0, 100].
        """
        if not papers:
            return {}

        current_year = datetime.now().year

        # Step 1: annual citation rates
        annual_rates: Dict[str, float] = {}
        for paper in papers:
            citations = paper.citation_count if paper.citation_count is not None else 0
            years = max(current_year - paper.year, 1)  # at least 1 year
            annual_rates[paper.doi] = citations / years

        # Step 2: min-max normalisation
        rates = list(annual_rates.values())
        min_rate = min(rates)
        max_rate = max(rates)
        spread = max_rate - min_rate

        result: Dict[str, float] = {}
        if spread == 0:
            # All papers have the same annual rate → normalise to 0
            for doi in annual_rates:
                result[doi] = 0.0
        else:
            for doi, rate in annual_rates.items():
                result[doi] = ((rate - min_rate) / spread) * 100.0

        return result

    # ------------------------------------------------------------------
    # Q-Score  (Requirements 3.1, 3.2, 3.7)
    # ------------------------------------------------------------------

    def calculate_qscore(
        self,
        relevance: float,
        citation_norm: float,
        recency: float,
        venue: float,
    ) -> float:
        """Compute the weighted Q-Score and clamp to [0, 100].

        Formula (Requirement 3.1):
            Q = W1×relevance + W2×citation_norm + W3×recency + W4×venue

        The result is clipped to [0, 100] (Requirement 3.7).
        """
        raw = (
            self.weights.relevance * relevance
            + self.weights.citation * citation_norm
            + self.weights.recency * recency
            + self.weights.venue * venue
        )
        return max(0.0, min(100.0, raw))


class PaperClassifier:
    """Classify papers by Q-Score thresholds and sort by score.

    Thresholds (Requirements 4.2, 4.3, 4.4):
        Q-Score >= 60  → AUTO_DOWNLOAD
        30 <= Q-Score < 60 → PENDING_REVIEW
        Q-Score < 30   → FOLDED

    Sorting (Requirement 4.1):
        Papers are sorted by Q-Score in descending order.
    """

    # Classification thresholds
    _AUTO_DOWNLOAD_THRESHOLD: float = 60.0
    _PENDING_REVIEW_THRESHOLD: float = 30.0

    def classify(self, paper: ScoredPaper) -> PaperStatus:
        """Classify a paper based on its Q-Score total.

        Args:
            paper: A scored paper with a computed Q-Score breakdown.

        Returns:
            PaperStatus.AUTO_DOWNLOAD if Q-Score >= 60,
            PaperStatus.PENDING_REVIEW if 30 <= Q-Score < 60,
            PaperStatus.FOLDED if Q-Score < 30.
        """
        qscore = paper.qscore.total
        if qscore >= self._AUTO_DOWNLOAD_THRESHOLD:
            return PaperStatus.AUTO_DOWNLOAD
        elif qscore >= self._PENDING_REVIEW_THRESHOLD:
            return PaperStatus.PENDING_REVIEW
        else:
            return PaperStatus.FOLDED

    def sort_by_qscore(self, papers: List[ScoredPaper]) -> List[ScoredPaper]:
        """Sort papers by Q-Score in descending order (Requirement 4.1).

        Args:
            papers: List of scored papers to sort.

        Returns:
            A new list sorted by Q-Score total, highest first.
        """
        return sorted(papers, key=lambda p: p.qscore.total, reverse=True)
