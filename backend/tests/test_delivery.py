"""Tests for backend.delivery — Delivery module.

Validates PaperDelivery class:
- Filename generation with standardized format (Req 9.1)
- Special character replacement (Req 9.3)
- Metadata saving with DOI uniqueness (Req 9.2, 9.4)
- PDF file delivery (move + rename + metadata persistence)

Requirements: 9.1, 9.2, 9.3, 9.4
"""

from pathlib import Path
from typing import List, Optional

import pytest

from backend.delivery import PaperDelivery
from backend.models import (
    PaperMetadata,
    PaperStatus,
    QScoreBreakdown,
    ScoredPaper,
)
from backend.storage import MetadataStore


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_paper_metadata(
    doi: str = "10.1145/12345",
    title: str = "A Study on HCI",
    authors: Optional[List[str]] = None,
    year: int = 2024,
    venue: str = "CHI",
    source: str = "dblp",
    abstract: Optional[str] = "An abstract.",
) -> PaperMetadata:
    return PaperMetadata(
        doi=doi,
        title=title,
        authors=authors if authors is not None else ["Zhang Wei", "Li Ming"],
        year=year,
        venue=venue,
        source=source,
        abstract=abstract,
    )


def _make_scored_paper(
    doi: str = "10.1145/12345",
    title: str = "A Study on HCI",
    authors: Optional[List[str]] = None,
    year: int = 2024,
    venue: str = "CHI",
    relevance_reason: str = "Directly related to HCI research",
    summary: str = "本文研究了HCI领域的新方法",
    topic_tag: str = "方法类",
    status: PaperStatus = PaperStatus.AUTO_DOWNLOAD,
) -> ScoredPaper:
    return ScoredPaper(
        metadata=_make_paper_metadata(
            doi=doi, title=title, authors=authors, year=year, venue=venue
        ),
        qscore=QScoreBreakdown(
            relevance=85.0,
            citation_normalized=60.0,
            recency=100.0,
            venue=100.0,
            total=85.25,
        ),
        status=status,
        relevance_reason=relevance_reason,
        summary=summary,
        topic_tag=topic_tag,
    )


def _create_temp_pdf(tmp_path: Path, name: str = "temp.pdf") -> Path:
    """Create a temporary file with a valid PDF header."""
    pdf_path = tmp_path / name
    pdf_path.write_bytes(b"%PDF-1.4 fake content")
    return pdf_path


# ---------------------------------------------------------------------------
# TestGenerateFilename
# ---------------------------------------------------------------------------


class TestGenerateFilename:
    """Tests for PaperDelivery.generate_filename()."""

    def test_basic_filename_format(self):
        """Filename follows [会议]_[年份]_[第一作者]_[标题缩写].pdf pattern."""
        delivery = PaperDelivery()
        paper = _make_paper_metadata(
            venue="CHI", year=2024, authors=["Zhang Wei"], title="A Study on HCI"
        )
        filename = delivery.generate_filename(paper)
        assert filename == "CHI_2024_Zhang_Wei_A_Study_on_HCI.pdf"

    def test_special_characters_replaced(self):
        """Filesystem-unsafe characters are replaced with underscores (Req 9.3)."""
        delivery = PaperDelivery()
        paper = _make_paper_metadata(
            venue="CHI/UIST",
            year=2024,
            authors=["O'Brien, John"],
            title="What's New? A <Study> of \"HCI\" & More!",
        )
        filename = delivery.generate_filename(paper)
        # No slashes, quotes, angle brackets, ampersands, or exclamation marks
        assert "/" not in filename
        assert "<" not in filename
        assert ">" not in filename
        assert '"' not in filename
        assert "&" not in filename
        assert "!" not in filename
        assert "'" not in filename
        assert filename.endswith(".pdf")

    def test_title_abbreviation(self):
        """Long titles are abbreviated to first 5 words."""
        delivery = PaperDelivery()
        paper = _make_paper_metadata(
            title="This Is A Very Long Title That Should Be Truncated"
        )
        filename = delivery.generate_filename(paper)
        # Title part should contain at most 5 words
        # Full filename: CHI_2024_Zhang_Wei_This_Is_A_Very_Long.pdf
        assert "That" not in filename
        assert "Should" not in filename
        assert "Truncated" not in filename

    def test_empty_authors_uses_unknown(self):
        """When authors list is empty, 'Unknown' is used."""
        delivery = PaperDelivery()
        paper = _make_paper_metadata(authors=[])
        filename = delivery.generate_filename(paper)
        assert "Unknown" in filename

    def test_unicode_characters_in_venue(self):
        """Unicode characters in venue name are handled."""
        delivery = PaperDelivery()
        paper = _make_paper_metadata(venue="计算机学报")
        filename = delivery.generate_filename(paper)
        assert filename.endswith(".pdf")
        # Unicode word characters should be preserved by \w in regex
        assert "计算机学报" in filename

    def test_colons_and_semicolons_replaced(self):
        """Colons and semicolons in title are replaced."""
        delivery = PaperDelivery()
        paper = _make_paper_metadata(
            title="HCI: A Review; Methods and Results"
        )
        filename = delivery.generate_filename(paper)
        assert ":" not in filename
        assert ";" not in filename

    def test_consecutive_special_chars_collapsed(self):
        """Multiple consecutive special characters become a single underscore."""
        delivery = PaperDelivery()
        paper = _make_paper_metadata(title="A   B///C")
        filename = delivery.generate_filename(paper)
        # Should not have multiple consecutive underscores
        assert "___" not in filename

    def test_parentheses_replaced(self):
        """Parentheses in title are replaced with underscores."""
        delivery = PaperDelivery()
        paper = _make_paper_metadata(title="Study (Part 1) of HCI")
        filename = delivery.generate_filename(paper)
        assert "(" not in filename
        assert ")" not in filename


# ---------------------------------------------------------------------------
# TestSaveMetadata
# ---------------------------------------------------------------------------


class TestSaveMetadata:
    """Tests for PaperDelivery.save_metadata()."""

    def test_saves_all_required_fields(self, tmp_path: Path):
        """Metadata record contains DOI, title, authors, abstract, Q-Score,
        relevance reason, summary, and topic tag (Req 9.2)."""
        store = MetadataStore(tmp_path / "metadata.json")
        delivery = PaperDelivery()
        paper = _make_scored_paper()

        delivery.save_metadata(paper, store)

        records = store.load()
        assert len(records) == 1
        rec = records[0]
        assert rec["doi"] == "10.1145/12345"
        assert rec["title"] == "A Study on HCI"
        assert rec["authors"] == ["Zhang Wei", "Li Ming"]
        assert rec["abstract"] == "An abstract."
        assert rec["qscore"]["total"] == 85.25
        assert rec["relevance_reason"] == "Directly related to HCI research"
        assert rec["summary"] == "本文研究了HCI领域的新方法"
        assert rec["topic_tag"] == "方法类"

    def test_doi_uniqueness_enforced(self, tmp_path: Path):
        """Duplicate DOI is rejected — only one record per DOI (Req 9.4)."""
        store = MetadataStore(tmp_path / "metadata.json")
        delivery = PaperDelivery()

        paper1 = _make_scored_paper(doi="10.1145/111")
        paper2 = _make_scored_paper(doi="10.1145/111", title="Different Title")

        delivery.save_metadata(paper1, store)
        delivery.save_metadata(paper2, store)

        records = store.load()
        assert len(records) == 1
        assert records[0]["title"] == "A Study on HCI"  # first one wins

    def test_multiple_unique_dois(self, tmp_path: Path):
        """Multiple papers with different DOIs are all saved."""
        store = MetadataStore(tmp_path / "metadata.json")
        delivery = PaperDelivery()

        for i in range(5):
            paper = _make_scored_paper(doi=f"10.1145/{i:05d}")
            delivery.save_metadata(paper, store)

        records = store.load()
        assert len(records) == 5
        dois = {r["doi"] for r in records}
        assert len(dois) == 5

    def test_optional_fields_default_to_empty_string(self, tmp_path: Path):
        """When optional fields are None, they default to empty strings."""
        store = MetadataStore(tmp_path / "metadata.json")
        delivery = PaperDelivery()
        paper = _make_scored_paper()
        paper.relevance_reason = None
        paper.summary = None
        paper.topic_tag = None

        delivery.save_metadata(paper, store)

        records = store.load()
        rec = records[0]
        assert rec["relevance_reason"] == ""
        assert rec["summary"] == ""
        assert rec["topic_tag"] == ""


# ---------------------------------------------------------------------------
# TestDeliver
# ---------------------------------------------------------------------------


class TestDeliver:
    """Tests for PaperDelivery.deliver()."""

    def test_moves_pdf_to_papers_dir(self, tmp_path: Path):
        """PDF is moved from temp location to papers/ directory."""
        papers_dir = tmp_path / "papers"
        delivery = PaperDelivery(papers_dir=papers_dir)
        store = MetadataStore(tmp_path / "metadata.json")
        temp_pdf = _create_temp_pdf(tmp_path)
        paper = _make_scored_paper()

        result_path = delivery.deliver(paper, str(temp_pdf), store)

        assert Path(result_path).exists()
        assert Path(result_path).parent == papers_dir
        assert not temp_pdf.exists()  # original moved

    def test_creates_papers_dir_if_missing(self, tmp_path: Path):
        """papers/ directory is created automatically if it doesn't exist."""
        papers_dir = tmp_path / "new_papers_dir"
        delivery = PaperDelivery(papers_dir=papers_dir)
        store = MetadataStore(tmp_path / "metadata.json")
        temp_pdf = _create_temp_pdf(tmp_path)
        paper = _make_scored_paper()

        delivery.deliver(paper, str(temp_pdf), store)

        assert papers_dir.exists()

    def test_updates_paper_fields(self, tmp_path: Path):
        """Paper's pdf_path, filename, and status are updated after delivery."""
        papers_dir = tmp_path / "papers"
        delivery = PaperDelivery(papers_dir=papers_dir)
        store = MetadataStore(tmp_path / "metadata.json")
        temp_pdf = _create_temp_pdf(tmp_path)
        paper = _make_scored_paper()

        result_path = delivery.deliver(paper, str(temp_pdf), store)

        assert paper.pdf_path == result_path
        assert paper.filename is not None
        assert paper.filename.endswith(".pdf")
        assert paper.status == PaperStatus.DOWNLOADED

    def test_metadata_saved_after_delivery(self, tmp_path: Path):
        """Metadata is persisted to the store after delivery."""
        papers_dir = tmp_path / "papers"
        delivery = PaperDelivery(papers_dir=papers_dir)
        store = MetadataStore(tmp_path / "metadata.json")
        temp_pdf = _create_temp_pdf(tmp_path)
        paper = _make_scored_paper()

        delivery.deliver(paper, str(temp_pdf), store)

        records = store.load()
        assert len(records) == 1
        assert records[0]["doi"] == paper.metadata.doi
        assert records[0]["pdf_path"] != ""
        assert records[0]["filename"] != ""

    def test_file_not_found_raises(self, tmp_path: Path):
        """FileNotFoundError raised when temp PDF doesn't exist."""
        papers_dir = tmp_path / "papers"
        delivery = PaperDelivery(papers_dir=papers_dir)
        store = MetadataStore(tmp_path / "metadata.json")
        paper = _make_scored_paper()

        with pytest.raises(FileNotFoundError):
            delivery.deliver(paper, "/nonexistent/path.pdf", store)

    def test_filename_conflict_resolution(self, tmp_path: Path):
        """When a file with the same name exists, a numeric suffix is appended."""
        papers_dir = tmp_path / "papers"
        delivery = PaperDelivery(papers_dir=papers_dir)
        store = MetadataStore(tmp_path / "metadata.json")

        # Deliver first paper
        temp_pdf1 = _create_temp_pdf(tmp_path, "temp1.pdf")
        paper1 = _make_scored_paper(doi="10.1145/001")
        path1 = delivery.deliver(paper1, str(temp_pdf1), store)

        # Deliver second paper with same metadata (same generated filename)
        temp_pdf2 = _create_temp_pdf(tmp_path, "temp2.pdf")
        paper2 = _make_scored_paper(doi="10.1145/002")
        path2 = delivery.deliver(paper2, str(temp_pdf2), store)

        # Both files should exist with different names
        assert Path(path1).exists()
        assert Path(path2).exists()
        assert path1 != path2
        assert "_2" in Path(path2).stem

    def test_delivered_pdf_content_preserved(self, tmp_path: Path):
        """The PDF content is preserved after move."""
        papers_dir = tmp_path / "papers"
        delivery = PaperDelivery(papers_dir=papers_dir)
        store = MetadataStore(tmp_path / "metadata.json")
        original_content = b"%PDF-1.4 test content here"
        temp_pdf = tmp_path / "temp.pdf"
        temp_pdf.write_bytes(original_content)
        paper = _make_scored_paper()

        result_path = delivery.deliver(paper, str(temp_pdf), store)

        assert Path(result_path).read_bytes() == original_content
