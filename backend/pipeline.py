"""Pipeline orchestration for AutoPaper Hunter.

Implements the PaperPipeline class that orchestrates the full paper processing
flow: Fetcher → Filter → Ranker(Brain) → Resolver → Downloader → Delivery.

Integrates WebSocket progress broadcasting at each major step.

Requirements: 1.1, 2.1, 3.1, 4.1, 5.1, 6.1, 9.1
"""

from __future__ import annotations

import logging
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Coroutine, Dict, List, Optional

from backend.models import (
    FetchTask,
    PaperMetadata,
    PaperStatus,
    QScoreBreakdown,
    RelevanceResult,
    ScoredPaper,
    TaskProgress,
)

logger = logging.getLogger(__name__)

# Type alias for the async progress callback
ProgressCallback = Callable[[TaskProgress], Coroutine[Any, Any, None]]


@dataclass
class PipelineResult:
    """Summary of a pipeline execution.

    Attributes:
        task_id: The task identifier.
        discovered: Number of papers discovered from the source API.
        filtered: Number of papers after keyword filtering.
        after_dedup: Number of papers after deduplication.
        auto_download: Number of papers classified as AUTO_DOWNLOAD.
        pending_review: Number of papers classified as PENDING_REVIEW.
        folded: Number of papers classified as FOLDED.
        resolved: Number of papers with resolved OA links.
        paywall_locked: Number of papers marked as PAYWALL_LOCKED.
        downloaded: Number of papers successfully downloaded.
        delivered: Number of papers successfully delivered (renamed + metadata saved).
        failed: Number of papers that failed during download/delivery.
        scored_papers: The full list of scored papers after pipeline completion.
        errors: List of error messages encountered during the pipeline.
    """

    task_id: str = ""
    discovered: int = 0
    filtered: int = 0
    after_dedup: int = 0
    auto_download: int = 0
    pending_review: int = 0
    folded: int = 0
    resolved: int = 0
    paywall_locked: int = 0
    downloaded: int = 0
    delivered: int = 0
    failed: int = 0
    scored_papers: List[ScoredPaper] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)


class PaperPipeline:
    """Orchestrate the full paper processing pipeline.

    The pipeline executes the following steps in order:
    1. **Fetch** — Retrieve paper metadata from DBLP or Crossref.
    2. **Filter** — Apply keyword filtering and DOI deduplication.
    3. **Rank** — Evaluate relevance via Brain (LLM), calculate Q-Scores,
       and classify papers (AUTO_DOWNLOAD / PENDING_REVIEW / FOLDED).
    4. **Resolve** — For AUTO_DOWNLOAD papers, resolve OA download links.
    5. **Download** — Download PDFs for resolved papers.
    6. **Deliver** — Rename PDFs and persist metadata.

    Progress is broadcast via an optional async callback at each major step.

    Parameters
    ----------
    dblp_fetcher:
        DblpFetcher instance for conference paper retrieval.
    crossref_fetcher:
        CrossrefFetcher instance for journal paper retrieval.
    paper_filter:
        PaperFilter instance for keyword filtering and deduplication.
    qscore_calculator:
        QScoreCalculator instance for Q-Score computation.
    paper_classifier:
        PaperClassifier instance for status classification.
    brain:
        BrainService instance for LLM-based relevance evaluation.
        May be ``None`` if no LLM evaluation is desired.
    oa_resolver:
        OAResolver instance for OA link resolution.
    downloader:
        PdfDownloader instance for PDF downloading.
    delivery:
        PaperDelivery instance for file renaming and metadata persistence.
    dedup_store:
        DedupStore instance for DOI deduplication records.
    metadata_store:
        MetadataStore instance for paper metadata persistence.
    venue_tier_store:
        VenueTierStore instance for venue tier lookups.
    progress_callback:
        Optional async function called with TaskProgress at each step.
    """

    def __init__(
        self,
        *,
        dblp_fetcher,
        crossref_fetcher,
        paper_filter,
        qscore_calculator,
        paper_classifier,
        brain=None,
        oa_resolver,
        downloader,
        delivery,
        dedup_store,
        metadata_store,
        venue_tier_store,
        metadata_enricher=None,
        progress_callback: Optional[ProgressCallback] = None,
    ) -> None:
        self._dblp_fetcher = dblp_fetcher
        self._crossref_fetcher = crossref_fetcher
        self._paper_filter = paper_filter
        self._qscore_calculator = qscore_calculator
        self._paper_classifier = paper_classifier
        self._brain = brain
        self._oa_resolver = oa_resolver
        self._downloader = downloader
        self._delivery = delivery
        self._dedup_store = dedup_store
        self._metadata_store = metadata_store
        self._venue_tier_store = venue_tier_store
        self._metadata_enricher = metadata_enricher
        self._progress_callback = progress_callback

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def run(self, task: FetchTask) -> PipelineResult:
        """Execute the full pipeline for a given task.

        Parameters
        ----------
        task:
            The FetchTask describing what to fetch and how to process it.

        Returns
        -------
        PipelineResult
            Summary statistics and the list of scored papers.
        """
        result = PipelineResult(task_id=task.id)
        progress = TaskProgress(task_id=task.id)

        # ----------------------------------------------------------
        # Step 1: Fetch paper metadata
        # ----------------------------------------------------------
        progress.status = "fetching"
        progress.message = f"正在从 {'DBLP' if task.venue_key else 'Crossref'} 获取论文..."
        await self._broadcast(progress)

        papers = await self._step_fetch(task, result)
        result.discovered = len(papers)
        progress.discovered = len(papers)

        if not papers:
            if result.errors:
                progress.status = "error"
                progress.message = f"获取失败: {result.errors[-1]}"
            else:
                progress.status = "no_results"
                progress.message = "未找到任何论文，请检查会议名称或年份是否正确"
            await self._broadcast(progress)
            logger.info("Task %s: no papers fetched, pipeline complete.", task.id)
            return result

        progress.message = f"已发现 {len(papers)} 篇论文"
        await self._broadcast(progress)

        # ----------------------------------------------------------
        # Step 1b: Enrich metadata (abstract + citations) via Semantic Scholar
        # ----------------------------------------------------------
        if self._metadata_enricher is not None:
            progress.status = "enriching"
            progress.message = f"正在从 Semantic Scholar 补充摘要和引用数据（{len(papers)} 篇）..."
            await self._broadcast(progress)
            try:
                papers = await self._metadata_enricher.enrich(papers)
                abstract_count = sum(1 for p in papers if p.abstract)
                progress.message = f"数据补充完成: {abstract_count}/{len(papers)} 篇有摘要"
                await self._broadcast(progress)
            except Exception as exc:
                logger.warning("Metadata enrichment failed: %s", exc)
                progress.message = f"数据补充失败，继续处理..."
                await self._broadcast(progress)

        # ----------------------------------------------------------
        # Step 2: Filter by keywords + deduplicate
        # ----------------------------------------------------------
        progress.status = "filtering"
        progress.message = "正在进行关键词过滤和去重..."
        await self._broadcast(progress)

        filtered, papers = self._step_filter(task, papers, result)

        if not filtered:
            progress.status = "no_results"
            progress.message = f"关键词过滤后无匹配论文（共 {result.discovered} 篇）"
            await self._broadcast(progress)
            logger.info("Task %s: no papers after keyword filtering, pipeline complete.", task.id)
            return result

        if not papers:
            progress.status = "no_results"
            progress.message = f"关键词匹配 {len(filtered)} 篇，但全部已在之前的任务中处理过（去重）"
            await self._broadcast(progress)
            logger.info("Task %s: all %d filtered papers are duplicates, pipeline complete.", task.id, len(filtered))
            return result

        progress.message = f"过滤后剩余 {len(papers)} 篇新论文（关键词匹配 {len(filtered)} 篇，共发现 {result.discovered} 篇）"
        await self._broadcast(progress)

        # ----------------------------------------------------------
        # Step 3: Rank — relevance evaluation + Q-Score + classify
        # ----------------------------------------------------------
        progress.status = "ranking"
        progress.message = f"正在评估 {len(papers)} 篇论文的相关性..."
        await self._broadcast(progress)

        scored_papers = await self._step_rank(task, papers, result)
        result.scored_papers = scored_papers

        # Count classifications
        for sp in scored_papers:
            if sp.status == PaperStatus.AUTO_DOWNLOAD:
                result.auto_download += 1
            elif sp.status == PaperStatus.PENDING_REVIEW:
                result.pending_review += 1
            elif sp.status == PaperStatus.FOLDED:
                result.folded += 1

        # total = number of papers to download (auto_download)
        progress.total = result.auto_download
        progress.message = f"评分完成: {result.auto_download} 篇自动下载, {result.pending_review} 篇待审核, {result.folded} 篇折叠"
        await self._broadcast(progress)

        # ----------------------------------------------------------
        # Step 3b: Generate summaries + cluster (via Brain LLM)
        # ----------------------------------------------------------
        if self._brain is not None:
            await self._step_enrich(scored_papers, result)

        # ----------------------------------------------------------
        # Step 4–6: Resolve → Download → Deliver (only AUTO_DOWNLOAD)
        # ----------------------------------------------------------
        auto_papers = [sp for sp in scored_papers if sp.status == PaperStatus.AUTO_DOWNLOAD]

        if auto_papers:
            progress.status = "downloading"
            progress.message = f"正在下载 {len(auto_papers)} 篇论文..."
            await self._broadcast(progress)

        for sp in auto_papers:
            progress.downloading += 1
            await self._broadcast(progress)

            success = await self._step_resolve_download_deliver(sp, result)
            progress.downloading -= 1
            if success:
                progress.completed += 1
                result.delivered += 1
            else:
                progress.failed += 1

            progress.message = f"下载进度: {progress.completed} 完成, {progress.failed} 失败"
            await self._broadcast(progress)

        # Final status
        progress.status = "done"
        progress.message = f"任务完成！发现 {result.discovered} 篇, 下载 {result.delivered} 篇"
        await self._broadcast(progress)

        # Save metadata for non-AUTO_DOWNLOAD papers too (without PDF)
        for sp in scored_papers:
            if sp.status != PaperStatus.AUTO_DOWNLOAD:
                try:
                    self._delivery.save_metadata(sp, self._metadata_store)
                except Exception as exc:
                    error_msg = f"Failed to save metadata for {sp.metadata.doi}: {exc}"
                    logger.error(error_msg)
                    result.errors.append(error_msg)

        logger.info(
            "Task %s complete: discovered=%d, filtered=%d, dedup=%d, "
            "auto=%d, review=%d, folded=%d, downloaded=%d, failed=%d",
            task.id,
            result.discovered,
            result.filtered,
            result.after_dedup,
            result.auto_download,
            result.pending_review,
            result.folded,
            result.downloaded,
            result.failed,
        )
        return result

    # ------------------------------------------------------------------
    # Pipeline steps
    # ------------------------------------------------------------------

    async def _step_fetch(
        self, task: FetchTask, result: PipelineResult
    ) -> List[PaperMetadata]:
        """Step 1: Fetch papers from DBLP or Crossref."""
        try:
            if task.venue_key:
                papers = await self._dblp_fetcher.fetch_conference(task.venue_key)
            elif task.issn:
                papers = await self._crossref_fetcher.fetch_journal(task.issn)
            else:
                error_msg = f"Task {task.id}: neither venue_key nor issn provided"
                logger.error(error_msg)
                result.errors.append(error_msg)
                return []
        except Exception as exc:
            error_msg = f"Task {task.id}: fetch failed — {exc}"
            logger.error(error_msg)
            result.errors.append(error_msg)
            return []

        return papers

    def _step_filter(
        self,
        task: FetchTask,
        papers: List[PaperMetadata],
        result: PipelineResult,
    ) -> List[PaperMetadata]:
        """Step 2: Keyword filter + deduplication."""
        # Keyword filtering
        filtered = self._paper_filter.filter_by_keywords(papers, task.keywords)
        result.filtered = len(filtered)

        # Deduplication
        deduped = self._paper_filter.deduplicate(filtered, self._dedup_store)
        result.after_dedup = len(deduped)

        return filtered, deduped

    async def _step_rank(
        self,
        task: FetchTask,
        papers: List[PaperMetadata],
        result: PipelineResult,
    ) -> List[ScoredPaper]:
        """Step 3: Evaluate relevance, compute Q-Scores, classify, and sort."""
        # 3a. Relevance evaluation via Brain (if research_topic provided)
        relevance_map: Dict[str, RelevanceResult] = {}
        if task.research_topic and self._brain is not None:
            try:
                relevance_results = await self._brain.evaluate_relevance(
                    task.research_topic, papers
                )
                for rr in relevance_results:
                    relevance_map[rr.doi] = rr
            except Exception as exc:
                error_msg = f"Task {task.id}: Brain relevance evaluation failed — {exc}"
                logger.error(error_msg)
                result.errors.append(error_msg)
                # Continue with default relevance scores

        # 3b. Compute citation normalization across the batch
        citation_norms = self._qscore_calculator.normalize_citations(papers)

        # 3c. Load venue tier table
        venue_tiers = self._venue_tier_store.load()

        # 3d. Current year for recency calculation
        current_year = datetime.now().year

        # 3e. Build ScoredPaper list
        scored_papers: List[ScoredPaper] = []
        for paper in papers:
            # Relevance score
            rel_result = relevance_map.get(paper.doi)
            relevance_score = rel_result.score if rel_result else 50.0
            relevance_reason = rel_result.reason if rel_result else None

            # Component scores
            citation_norm = citation_norms.get(paper.doi, 0.0)
            recency = self._qscore_calculator.calculate_recency(paper.year, current_year)
            venue_score = self._qscore_calculator.calculate_venue_score(
                paper.venue, venue_tiers
            )

            # Q-Score
            total = self._qscore_calculator.calculate_qscore(
                relevance_score, citation_norm, recency, venue_score
            )

            breakdown = QScoreBreakdown(
                relevance=relevance_score,
                citation_normalized=citation_norm,
                recency=recency,
                venue=venue_score,
                total=total,
            )

            scored = ScoredPaper(
                metadata=paper,
                qscore=breakdown,
                status=PaperStatus.FOLDED,  # placeholder, will be classified below
                relevance_reason=relevance_reason,
            )

            # Classify
            scored.status = self._paper_classifier.classify(scored)
            scored_papers.append(scored)

        # 3f. Sort by Q-Score descending
        scored_papers = self._paper_classifier.sort_by_qscore(scored_papers)

        return scored_papers

    async def _step_resolve_download_deliver(
        self, paper: ScoredPaper, result: PipelineResult
    ) -> bool:
        """Steps 4–6 for a single paper: Resolve → Download → Deliver.

        Returns True on success, False on failure.
        """
        doi = paper.metadata.doi

        # Step 4: Resolve OA link
        try:
            resolve_result = await self._oa_resolver.resolve(doi)
        except Exception as exc:
            error_msg = f"Resolve failed for {doi}: {exc}"
            logger.error(error_msg)
            result.errors.append(error_msg)
            paper.status = PaperStatus.FAILED
            result.failed += 1
            return False

        if resolve_result.status == "paywall_locked":
            paper.status = PaperStatus.PAYWALL_LOCKED
            result.paywall_locked += 1
            return False

        result.resolved += 1

        # Step 5: Download PDF
        try:
            # Use a temporary file for the download
            temp_dir = Path(tempfile.gettempdir()) / "autopaper"
            temp_dir.mkdir(parents=True, exist_ok=True)
            temp_path = str(temp_dir / f"{doi.replace('/', '_')}.pdf")

            download_result = await self._downloader.download(
                url=resolve_result.url,
                dest_path=temp_path,
                doi=doi,
            )
        except Exception as exc:
            error_msg = f"Download failed for {doi}: {exc}"
            logger.error(error_msg)
            result.errors.append(error_msg)
            paper.status = PaperStatus.FAILED
            result.failed += 1
            return False

        if not download_result.success:
            paper.status = PaperStatus.FAILED
            result.failed += 1
            return False

        result.downloaded += 1

        # Step 6: Deliver (rename + save metadata)
        try:
            self._delivery.deliver(paper, temp_path, self._metadata_store)
        except Exception as exc:
            error_msg = f"Delivery failed for {doi}: {exc}"
            logger.error(error_msg)
            result.errors.append(error_msg)
            paper.status = PaperStatus.FAILED
            result.failed += 1
            return False

        return True

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    async def _step_enrich(
        self, scored_papers: List[ScoredPaper], result: PipelineResult
    ) -> None:
        """Step 3b: Generate Chinese summaries and cluster papers by topic.

        Uses the Brain LLM service to:
        - Generate a ≤50 char Chinese summary for each paper with an abstract
        - Cluster papers by research topic and assign topic_tag to each paper

        Errors are logged but do not interrupt the pipeline.
        """
        # Generate summaries
        for sp in scored_papers:
            if sp.metadata.abstract:
                try:
                    summary = await self._brain.generate_summary(sp.metadata.abstract)
                    if summary:
                        sp.summary = summary
                except Exception as exc:
                    logger.warning(
                        "Summary generation failed for %s: %s", sp.metadata.doi, exc
                    )

        # Cluster papers by topic
        try:
            papers_meta = [sp.metadata for sp in scored_papers]
            clusters = await self._brain.cluster_papers(papers_meta)
            # clusters is {label: [doi_list]}
            doi_to_tag: dict[str, str] = {}
            for label, dois in clusters.items():
                if isinstance(dois, list):
                    for doi in dois:
                        doi_to_tag[doi] = label
            for sp in scored_papers:
                tag = doi_to_tag.get(sp.metadata.doi)
                if tag:
                    sp.topic_tag = tag
        except Exception as exc:
            error_msg = f"Paper clustering failed: {exc}"
            logger.warning(error_msg)
            result.errors.append(error_msg)

    async def _broadcast(self, progress: TaskProgress) -> None:
        """Broadcast progress via the callback, if configured.

        Errors during broadcasting are logged but do not interrupt the pipeline.
        """
        if self._progress_callback is None:
            return
        try:
            await self._progress_callback(progress)
        except Exception as exc:
            logger.warning("Progress broadcast failed: %s", exc)
