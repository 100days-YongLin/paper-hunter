"""Tests for backend.ranker — Q-Score calculation.

Covers QScoreCalculator methods:
- calculate_recency: recency score mapping (Requirement 3.3)
- calculate_venue_score: venue tier mapping (Requirement 3.4)
- normalize_citations: annual citation min-max normalisation (Requirement 3.5)
- calculate_qscore: weighted sum clamped to [0, 100] (Requirements 3.1, 3.2, 3.7)

Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.7
"""

from typing import Optional

import pytest

from backend.models import PaperMetadata, QScoreWeights
from backend.ranker import QScoreCalculator


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def calculator() -> QScoreCalculator:
    """QScoreCalculator with default weights."""
    return QScoreCalculator()


@pytest.fixture()
def flat_tier_table() -> dict:
    """Flat venue→tier mapping for testing."""
    return {
        "CHI": "S",
        "UIST": "S",
        "DIS": "A",
        "NordiCHI": "B",
        "AVI": "C",
    }


@pytest.fixture()
def nested_tier_table() -> dict:
    """Nested tier→venues mapping (same format as venue_tiers.json)."""
    return {
        "S": {"CHI": "desc", "UIST": "desc"},
        "A": {"DIS": "desc"},
        "B": {"NordiCHI": "desc"},
        "C": {"AVI": "desc"},
    }


def _make_paper(
    doi: str = "10.1145/0001",
    year: int = 2024,
    citation_count: Optional[int] = None,
    venue: str = "CHI",
) -> PaperMetadata:
    """Helper to create a PaperMetadata with minimal required fields."""
    return PaperMetadata(
        doi=doi,
        title="Test Paper",
        authors=["Author"],
        year=year,
        venue=venue,
        source="dblp",
        citation_count=citation_count,
    )


# ===================================================================
# calculate_recency
# ===================================================================

class TestCalculateRecency:
    """Requirement 3.3 — recency score mapping."""

    @pytest.mark.parametrize(
        "year, current_year, expected",
        [
            (2024, 2024, 100.0),  # same year
            (2023, 2024, 80.0),   # 1 year ago
            (2022, 2024, 60.0),   # 2 years ago
            (2021, 2024, 40.0),   # 3 years ago
            (2020, 2024, 20.0),   # 4 years ago
            (2019, 2024, 10.0),   # 5 years ago
            (2010, 2024, 10.0),   # 14 years ago — still 10
            (2000, 2024, 10.0),   # 24 years ago
        ],
    )
    def test_recency_mapping(self, calculator, year, current_year, expected):
        assert calculator.calculate_recency(year, current_year) == expected

    def test_future_year_treated_as_current(self, calculator):
        """A paper published in the future should get the maximum score (100)."""
        assert calculator.calculate_recency(2025, 2024) == 100.0

    def test_same_year_boundary(self, calculator):
        """Year diff exactly 0 → 100."""
        assert calculator.calculate_recency(2000, 2000) == 100.0

    def test_exactly_five_years(self, calculator):
        """Year diff exactly 5 → 10."""
        assert calculator.calculate_recency(2019, 2024) == 10.0


# ===================================================================
# calculate_venue_score
# ===================================================================

class TestCalculateVenueScore:
    """Requirement 3.4 — venue tier score mapping."""

    def test_s_tier_flat(self, calculator, flat_tier_table):
        assert calculator.calculate_venue_score("CHI", flat_tier_table) == 100.0

    def test_a_tier_flat(self, calculator, flat_tier_table):
        assert calculator.calculate_venue_score("DIS", flat_tier_table) == 75.0

    def test_b_tier_flat(self, calculator, flat_tier_table):
        assert calculator.calculate_venue_score("NordiCHI", flat_tier_table) == 50.0

    def test_c_tier_flat(self, calculator, flat_tier_table):
        assert calculator.calculate_venue_score("AVI", flat_tier_table) == 25.0

    def test_unknown_venue_flat(self, calculator, flat_tier_table):
        assert calculator.calculate_venue_score("UnknownConf", flat_tier_table) == 10.0

    def test_s_tier_nested(self, calculator, nested_tier_table):
        assert calculator.calculate_venue_score("CHI", nested_tier_table) == 100.0

    def test_a_tier_nested(self, calculator, nested_tier_table):
        assert calculator.calculate_venue_score("DIS", nested_tier_table) == 75.0

    def test_b_tier_nested(self, calculator, nested_tier_table):
        assert calculator.calculate_venue_score("NordiCHI", nested_tier_table) == 50.0

    def test_c_tier_nested(self, calculator, nested_tier_table):
        assert calculator.calculate_venue_score("AVI", nested_tier_table) == 25.0

    def test_unknown_venue_nested(self, calculator, nested_tier_table):
        assert calculator.calculate_venue_score("UnknownConf", nested_tier_table) == 10.0

    def test_none_tier_table(self, calculator):
        """When no tier table is provided, all venues score 10 (Unknown)."""
        assert calculator.calculate_venue_score("CHI", None) == 10.0

    def test_case_insensitive_lookup(self, calculator, flat_tier_table):
        """Venue lookup should be case-insensitive."""
        assert calculator.calculate_venue_score("chi", flat_tier_table) == 100.0
        assert calculator.calculate_venue_score("Chi", flat_tier_table) == 100.0

    def test_whitespace_trimmed(self, calculator, flat_tier_table):
        """Leading/trailing whitespace in venue name should be ignored."""
        assert calculator.calculate_venue_score("  CHI  ", flat_tier_table) == 100.0

    def test_empty_venue_string(self, calculator, flat_tier_table):
        """Empty venue string → Unknown (10)."""
        assert calculator.calculate_venue_score("", flat_tier_table) == 10.0


# ===================================================================
# normalize_citations
# ===================================================================

class TestNormalizeCitations:
    """Requirement 3.5 — annual citation min-max normalisation to [0, 100]."""

    def test_empty_list(self, calculator):
        assert calculator.normalize_citations([]) == {}

    def test_single_paper_returns_zero(self, calculator):
        """A single paper has no spread → normalised to 0."""
        papers = [_make_paper(doi="10.1/a", year=2024, citation_count=50)]
        result = calculator.normalize_citations(papers)
        assert result["10.1/a"] == 0.0

    def test_two_papers_min_max(self, calculator):
        """With two papers, the lower annual rate → 0, higher → 100."""
        papers = [
            _make_paper(doi="10.1/low", year=2024, citation_count=0),
            _make_paper(doi="10.1/high", year=2024, citation_count=100),
        ]
        result = calculator.normalize_citations(papers)
        assert result["10.1/low"] == 0.0
        assert result["10.1/high"] == 100.0

    def test_all_same_citations_returns_zero(self, calculator):
        """When all papers have the same annual rate, all normalise to 0."""
        papers = [
            _make_paper(doi="10.1/a", year=2024, citation_count=10),
            _make_paper(doi="10.1/b", year=2024, citation_count=10),
            _make_paper(doi="10.1/c", year=2024, citation_count=10),
        ]
        result = calculator.normalize_citations(papers)
        assert all(v == 0.0 for v in result.values())

    def test_none_citation_treated_as_zero(self, calculator):
        """Papers with citation_count=None should be treated as 0."""
        papers = [
            _make_paper(doi="10.1/none", year=2024, citation_count=None),
            _make_paper(doi="10.1/some", year=2024, citation_count=50),
        ]
        result = calculator.normalize_citations(papers)
        assert result["10.1/none"] == 0.0
        assert result["10.1/some"] == 100.0

    def test_annual_rate_accounts_for_age(self, calculator):
        """Older papers with more total citations may have lower annual rates."""
        # Paper A: 100 citations over ~10 years → ~10/year
        # Paper B: 30 citations over ~1 year → ~30/year
        # Paper B should have a higher normalised score
        papers = [
            _make_paper(doi="10.1/old", year=2014, citation_count=100),
            _make_paper(doi="10.1/new", year=2024, citation_count=30),
        ]
        result = calculator.normalize_citations(papers)
        assert result["10.1/new"] == 100.0
        assert result["10.1/old"] == 0.0

    def test_results_in_range(self, calculator):
        """All normalised values should be in [0, 100]."""
        papers = [
            _make_paper(doi=f"10.1/{i}", year=2020 + i, citation_count=i * 10)
            for i in range(5)
        ]
        result = calculator.normalize_citations(papers)
        for score in result.values():
            assert 0.0 <= score <= 100.0

    def test_year_less_than_one_year_uses_one(self, calculator):
        """Papers published in the current year use 1 as the divisor (not 0)."""
        import datetime
        current_year = datetime.datetime.now().year
        papers = [
            _make_paper(doi="10.1/current", year=current_year, citation_count=20),
            _make_paper(doi="10.1/old", year=current_year - 2, citation_count=20),
        ]
        result = calculator.normalize_citations(papers)
        # current year paper: 20/1 = 20 annual rate
        # 2 years old paper: 20/2 = 10 annual rate
        # So current year paper should have higher normalised score
        assert result["10.1/current"] == 100.0
        assert result["10.1/old"] == 0.0


# ===================================================================
# calculate_qscore
# ===================================================================

class TestCalculateQscore:
    """Requirements 3.1, 3.2, 3.7 — weighted sum clamped to [0, 100]."""

    def test_default_weights_sum_to_one(self):
        """Requirement 3.2: default weights sum to 1.0."""
        w = QScoreWeights()
        total = w.relevance + w.citation + w.recency + w.venue
        assert abs(total - 1.0) < 1e-6

    def test_all_components_100(self, calculator):
        """All components at max → Q-Score = 100."""
        score = calculator.calculate_qscore(100, 100, 100, 100)
        assert score == 100.0

    def test_all_components_zero(self, calculator):
        """All components at zero → Q-Score = 0."""
        score = calculator.calculate_qscore(0, 0, 0, 0)
        assert score == 0.0

    def test_weighted_calculation(self, calculator):
        """Verify the weighted sum formula with known values."""
        # Q = 0.35*80 + 0.25*60 + 0.15*100 + 0.25*75
        # Q = 28 + 15 + 15 + 18.75 = 76.75
        score = calculator.calculate_qscore(80, 60, 100, 75)
        assert abs(score - 76.75) < 1e-6

    def test_clamp_upper_bound(self, calculator):
        """Result should never exceed 100 even with extreme inputs."""
        score = calculator.calculate_qscore(200, 200, 200, 200)
        assert score == 100.0

    def test_clamp_lower_bound(self, calculator):
        """Result should never go below 0 even with negative inputs."""
        score = calculator.calculate_qscore(-50, -50, -50, -50)
        assert score == 0.0

    def test_custom_weights(self):
        """Q-Score with custom weights."""
        weights = QScoreWeights(relevance=0.4, citation=0.3, recency=0.1, venue=0.2)
        calc = QScoreCalculator(weights)
        # Q = 0.4*100 + 0.3*50 + 0.1*80 + 0.2*60
        # Q = 40 + 15 + 8 + 12 = 75
        score = calc.calculate_qscore(100, 50, 80, 60)
        assert abs(score - 75.0) < 1e-6

    def test_boundary_at_60(self, calculator):
        """Verify a score that lands exactly at 60."""
        # We need: 0.35*r + 0.25*c + 0.15*rec + 0.25*v = 60
        # With r=60, c=60, rec=60, v=60 → 60*(0.35+0.25+0.15+0.25) = 60*1.0 = 60
        score = calculator.calculate_qscore(60, 60, 60, 60)
        assert abs(score - 60.0) < 1e-6

    def test_boundary_at_30(self, calculator):
        """Verify a score that lands exactly at 30."""
        score = calculator.calculate_qscore(30, 30, 30, 30)
        assert abs(score - 30.0) < 1e-6

    def test_mixed_components(self, calculator):
        """High relevance but low other scores."""
        # Q = 0.35*100 + 0.25*0 + 0.15*10 + 0.25*10
        # Q = 35 + 0 + 1.5 + 2.5 = 39.0
        score = calculator.calculate_qscore(100, 0, 10, 10)
        assert abs(score - 39.0) < 1e-6


# ===================================================================
# Constructor
# ===================================================================

class TestQScoreCalculatorInit:
    """Constructor and weight configuration."""

    def test_default_weights(self):
        calc = QScoreCalculator()
        assert calc.weights.relevance == 0.35
        assert calc.weights.citation == 0.25
        assert calc.weights.recency == 0.15
        assert calc.weights.venue == 0.25

    def test_custom_weights(self):
        w = QScoreWeights(relevance=0.4, citation=0.3, recency=0.1, venue=0.2)
        calc = QScoreCalculator(w)
        assert calc.weights.relevance == 0.4


# ===================================================================
# PaperClassifier — classify
# ===================================================================

from backend.models import PaperStatus, QScoreBreakdown, ScoredPaper
from backend.ranker import PaperClassifier


def _make_scored_paper(qscore_total: float) -> ScoredPaper:
    """Helper to create a ScoredPaper with a given Q-Score total."""
    return ScoredPaper(
        metadata=_make_paper(doi=f"10.1145/{qscore_total}"),
        qscore=QScoreBreakdown(
            relevance=qscore_total,
            citation_normalized=qscore_total,
            recency=qscore_total,
            venue=qscore_total,
            total=qscore_total,
        ),
        status=PaperStatus.PENDING_REVIEW,  # initial status doesn't matter
    )


@pytest.fixture()
def classifier() -> PaperClassifier:
    """PaperClassifier instance."""
    return PaperClassifier()


class TestPaperClassifierClassify:
    """Requirements 4.2, 4.3, 4.4 — Q-Score threshold classification."""

    def test_qscore_100_auto_download(self, classifier):
        """Q-Score = 100 → AUTO_DOWNLOAD."""
        paper = _make_scored_paper(100.0)
        assert classifier.classify(paper) == PaperStatus.AUTO_DOWNLOAD

    def test_qscore_60_auto_download(self, classifier):
        """Q-Score = 60 (boundary) → AUTO_DOWNLOAD."""
        paper = _make_scored_paper(60.0)
        assert classifier.classify(paper) == PaperStatus.AUTO_DOWNLOAD

    def test_qscore_59_pending_review(self, classifier):
        """Q-Score = 59 → PENDING_REVIEW."""
        paper = _make_scored_paper(59.0)
        assert classifier.classify(paper) == PaperStatus.PENDING_REVIEW

    def test_qscore_30_pending_review(self, classifier):
        """Q-Score = 30 (boundary) → PENDING_REVIEW."""
        paper = _make_scored_paper(30.0)
        assert classifier.classify(paper) == PaperStatus.PENDING_REVIEW

    def test_qscore_29_folded(self, classifier):
        """Q-Score = 29 → FOLDED."""
        paper = _make_scored_paper(29.0)
        assert classifier.classify(paper) == PaperStatus.FOLDED

    def test_qscore_0_folded(self, classifier):
        """Q-Score = 0 → FOLDED."""
        paper = _make_scored_paper(0.0)
        assert classifier.classify(paper) == PaperStatus.FOLDED

    def test_qscore_just_above_60(self, classifier):
        """Q-Score = 60.01 → AUTO_DOWNLOAD."""
        paper = _make_scored_paper(60.01)
        assert classifier.classify(paper) == PaperStatus.AUTO_DOWNLOAD

    def test_qscore_just_below_30(self, classifier):
        """Q-Score = 29.99 → FOLDED."""
        paper = _make_scored_paper(29.99)
        assert classifier.classify(paper) == PaperStatus.FOLDED

    def test_qscore_mid_range_pending(self, classifier):
        """Q-Score = 45 → PENDING_REVIEW."""
        paper = _make_scored_paper(45.0)
        assert classifier.classify(paper) == PaperStatus.PENDING_REVIEW


# ===================================================================
# PaperClassifier — sort_by_qscore
# ===================================================================

class TestPaperClassifierSort:
    """Requirement 4.1 — Q-Score descending sort."""

    def test_sort_descending(self, classifier):
        """Papers should be sorted by Q-Score in descending order."""
        papers = [
            _make_scored_paper(30.0),
            _make_scored_paper(90.0),
            _make_scored_paper(60.0),
            _make_scored_paper(10.0),
            _make_scored_paper(75.0),
        ]
        sorted_papers = classifier.sort_by_qscore(papers)
        scores = [p.qscore.total for p in sorted_papers]
        assert scores == [90.0, 75.0, 60.0, 30.0, 10.0]

    def test_sort_empty_list(self, classifier):
        """Sorting an empty list should return an empty list."""
        assert classifier.sort_by_qscore([]) == []

    def test_sort_single_paper(self, classifier):
        """Sorting a single paper should return a list with that paper."""
        papers = [_make_scored_paper(50.0)]
        sorted_papers = classifier.sort_by_qscore(papers)
        assert len(sorted_papers) == 1
        assert sorted_papers[0].qscore.total == 50.0

    def test_sort_equal_scores(self, classifier):
        """Papers with equal Q-Scores should all appear (stable sort)."""
        papers = [
            _make_scored_paper(50.0),
            _make_scored_paper(50.0),
            _make_scored_paper(50.0),
        ]
        sorted_papers = classifier.sort_by_qscore(papers)
        assert len(sorted_papers) == 3
        assert all(p.qscore.total == 50.0 for p in sorted_papers)

    def test_sort_does_not_mutate_original(self, classifier):
        """sort_by_qscore should return a new list, not mutate the original."""
        papers = [
            _make_scored_paper(20.0),
            _make_scored_paper(80.0),
        ]
        original_scores = [p.qscore.total for p in papers]
        classifier.sort_by_qscore(papers)
        current_scores = [p.qscore.total for p in papers]
        assert current_scores == original_scores

    def test_sort_already_sorted(self, classifier):
        """Already sorted list should remain in the same order."""
        papers = [
            _make_scored_paper(100.0),
            _make_scored_paper(60.0),
            _make_scored_paper(30.0),
            _make_scored_paper(0.0),
        ]
        sorted_papers = classifier.sort_by_qscore(papers)
        scores = [p.qscore.total for p in sorted_papers]
        assert scores == [100.0, 60.0, 30.0, 0.0]

    def test_sort_reverse_order(self, classifier):
        """Reverse-ordered list should be correctly sorted descending."""
        papers = [
            _make_scored_paper(0.0),
            _make_scored_paper(30.0),
            _make_scored_paper(60.0),
            _make_scored_paper(100.0),
        ]
        sorted_papers = classifier.sort_by_qscore(papers)
        scores = [p.qscore.total for p in sorted_papers]
        assert scores == [100.0, 60.0, 30.0, 0.0]
