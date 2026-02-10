"""Delivery module for AutoPaper Hunter.

Provides the PaperDelivery class which handles:
- Standardized PDF filename generation: [会议]_[年份]_[第一作者]_[标题缩写].pdf (Req 9.1)
- Metadata persistence to metadata.json with DOI uniqueness (Req 9.2, 9.4)
- Special character replacement with underscores (Req 9.3)
- PDF file renaming and moving to the papers/ directory

Requirements: 9.1, 9.2, 9.3, 9.4
"""

from __future__ import annotations

import logging
import re
import shutil
from pathlib import Path
from typing import Optional

from backend.config import settings
from backend.models import PaperMetadata, PaperStatus, ScoredPaper
from backend.storage import MetadataStore

logger = logging.getLogger(__name__)

# Characters that are not allowed in filenames on common file systems.
# We replace anything that is NOT alphanumeric, underscore, hyphen, or dot.
_UNSAFE_CHAR_RE = re.compile(r'[^\w\-.]', re.UNICODE)

# Maximum number of words to use from the title for the abbreviated title part.
_TITLE_MAX_WORDS = 5


class PaperDelivery:
    """Standardized PDF naming and metadata delivery.

    Attributes:
        papers_dir: Target directory for delivered PDF files.
    """

    def __init__(self, papers_dir: Optional[Path] = None) -> None:
        """Initialise the delivery module.

        Args:
            papers_dir: Directory where PDFs are stored.
                Defaults to ``settings.papers_dir``.
        """
        self.papers_dir = Path(papers_dir) if papers_dir else settings.papers_dir

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def generate_filename(self, paper: PaperMetadata) -> str:
        """Generate a standardized filename for a paper.

        Format: ``[会议]_[年份]_[第一作者]_[标题缩写].pdf``

        - *会议*: ``paper.venue``
        - *年份*: ``paper.year``
        - *第一作者*: first entry in ``paper.authors`` (last name if possible)
        - *标题缩写*: first few words of the title

        All filesystem-unsafe characters are replaced with underscores (Req 9.3).

        Args:
            paper: Paper metadata.

        Returns:
            A sanitized filename string ending in ``.pdf``.
        """
        venue = self._sanitize(paper.venue)
        year = str(paper.year)
        first_author = self._sanitize(paper.authors[0]) if paper.authors else "Unknown"
        title_abbrev = self._abbreviate_title(paper.title)

        filename = f"{venue}_{year}_{first_author}_{title_abbrev}.pdf"
        return filename

    def save_metadata(self, paper: ScoredPaper, metadata_store: MetadataStore) -> None:
        """Persist paper metadata to the metadata store.

        Writes DOI, title, authors, abstract, Q-Score, LLM relevance reason,
        one-sentence summary, and topic tag (Req 9.2).
        Ensures DOI uniqueness via the store's ``add`` method (Req 9.4).

        Args:
            paper: The scored paper to persist.
            metadata_store: The MetadataStore instance to write to.
        """
        record = {
            "doi": paper.metadata.doi,
            "title": paper.metadata.title,
            "authors": paper.metadata.authors,
            "year": paper.metadata.year,
            "venue": paper.metadata.venue,
            "abstract": paper.metadata.abstract or "",
            "qscore": paper.qscore.model_dump(),
            "status": paper.status.value,
            "relevance_reason": paper.relevance_reason or "",
            "summary": paper.summary or "",
            "topic_tag": paper.topic_tag or "",
            "pdf_path": paper.pdf_path or "",
            "filename": paper.filename or "",
        }

        added = metadata_store.add(record)
        if not added:
            logger.warning(
                "DOI %s already exists in metadata store — skipping duplicate.",
                paper.metadata.doi,
            )

    def deliver(
        self,
        paper: ScoredPaper,
        temp_pdf_path: str,
        metadata_store: MetadataStore,
    ) -> str:
        """Move a downloaded PDF to the papers/ directory and save metadata.

        Steps:
        1. Generate a standardized filename.
        2. Move/rename the PDF from *temp_pdf_path* to ``papers/<filename>``.
        3. Update the paper's ``pdf_path`` and ``filename`` fields.
        4. Persist metadata to the store.

        Args:
            paper: The scored paper being delivered.
            temp_pdf_path: Path to the temporary downloaded PDF file.
            metadata_store: The MetadataStore instance to write to.

        Returns:
            The final path of the delivered PDF file.

        Raises:
            FileNotFoundError: If *temp_pdf_path* does not exist.
        """
        temp_path = Path(temp_pdf_path)
        if not temp_path.exists():
            raise FileNotFoundError(f"Temporary PDF not found: {temp_pdf_path}")

        # 1. Generate filename
        filename = self.generate_filename(paper.metadata)

        # 2. Ensure papers directory exists
        self.papers_dir.mkdir(parents=True, exist_ok=True)

        # 3. Resolve filename conflicts by appending a numeric suffix
        dest_path = self.papers_dir / filename
        dest_path = self._resolve_conflict(dest_path)

        # 4. Move the file
        shutil.move(str(temp_path), str(dest_path))

        # 5. Update paper fields
        final_filename = dest_path.name
        paper.pdf_path = str(dest_path)
        paper.filename = final_filename
        paper.status = PaperStatus.DOWNLOADED

        # 6. Save metadata
        self.save_metadata(paper, metadata_store)

        logger.info("Delivered paper %s → %s", paper.metadata.doi, dest_path)
        return str(dest_path)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _sanitize(text: str) -> str:
        """Replace filesystem-unsafe characters with underscores.

        Collapses consecutive underscores and strips leading/trailing ones.
        """
        result = _UNSAFE_CHAR_RE.sub("_", text)
        # Collapse multiple consecutive underscores
        result = re.sub(r'_+', '_', result)
        return result.strip("_")

    @staticmethod
    def _abbreviate_title(title: str) -> str:
        """Return a sanitized, abbreviated version of the title.

        Takes the first ``_TITLE_MAX_WORDS`` words, sanitizes them, and joins
        with underscores.
        """
        # Split on whitespace, take first N words
        words = title.split()[:_TITLE_MAX_WORDS]
        abbreviated = "_".join(words)
        # Sanitize the combined result
        result = _UNSAFE_CHAR_RE.sub("_", abbreviated)
        result = re.sub(r'_+', '_', result)
        return result.strip("_")

    @staticmethod
    def _resolve_conflict(dest_path: Path) -> Path:
        """If *dest_path* already exists, append ``_2``, ``_3``, etc.

        Returns the first non-conflicting path.
        """
        if not dest_path.exists():
            return dest_path

        stem = dest_path.stem
        suffix = dest_path.suffix
        parent = dest_path.parent
        counter = 2
        while True:
            candidate = parent / f"{stem}_{counter}{suffix}"
            if not candidate.exists():
                return candidate
            counter += 1
