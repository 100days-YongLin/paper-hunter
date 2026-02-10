"""FastAPI application and REST API routes for AutoPaper Hunter.

Implements all API endpoints for the Dashboard:
- Task management (create, list, detail, approve)
- Paper browsing (list with search/filter/sort, PDF preview, retry)
- Subscription management (CRUD)
- WebSocket real-time progress

Requirements: 13.2, 14.1, 14.2, 14.3, 14.4, 15.2, 15.3, 15.5
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import (
    BackgroundTasks,
    FastAPI,
    HTTPException,
    Query,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

from backend.config import Settings, load_settings
from backend.brain import BrainService
from backend.cf_session import CfSessionManager
from backend.delivery import PaperDelivery
from backend.downloader import PdfDownloader
from backend.fetcher import CrossrefFetcher, DblpFetcher, MetadataEnricher, PaperFilter
from backend.models import (
    FetchTask,
    PaperStatus,
    QScoreWeights,
    Subscription,
    TaskProgress,
)
from backend.pipeline import PaperPipeline
from backend.ranker import PaperClassifier, QScoreCalculator
from backend.resolver import OAResolver
from backend.storage import (
    DedupStore,
    FailedDownloadStore,
    MetadataStore,
    SubscriptionStore,
    TaskStore,
    VenueTierStore,
)
from backend.websocket_manager import WebSocketManager

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------


class CreateTaskRequest(BaseModel):
    """Request body for POST /api/tasks."""

    venue_key: Optional[str] = None
    issn: Optional[str] = None
    keywords: List[str] = []
    research_topic: Optional[str] = None
    weights: QScoreWeights = QScoreWeights()


class CreateTaskResponse(BaseModel):
    """Response body for POST /api/tasks."""

    id: str
    status: str


class ApproveRequest(BaseModel):
    """Request body for POST /api/tasks/{task_id}/approve."""

    dois: List[str]


class CreateSubscriptionRequest(BaseModel):
    """Request body for POST /api/subscriptions."""

    venue_key: Optional[str] = None
    issn: Optional[str] = None
    keywords: List[str] = []
    research_topic: Optional[str] = None
    cron_expression: Optional[str] = None
    interval_hours: Optional[int] = None


class BatchRetryRequest(BaseModel):
    """Request body for POST /api/papers/batch-retry."""

    dois: List[str]


class UpdateSettingsRequest(BaseModel):
    """Request body for PUT /api/settings."""

    deepseek_api_key: Optional[str] = None
    deepseek_api_url: Optional[str] = None


# ---------------------------------------------------------------------------
# Application factory
# ---------------------------------------------------------------------------


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application.

    Parameters
    ----------
    settings:
        Application settings. If ``None``, loads from environment.

    Returns
    -------
    FastAPI
        The configured application instance.
    """
    if settings is None:
        settings = load_settings()

    # Override with persisted settings from disk (e.g. API key set via UI)
    _persisted_path = Path(__file__).resolve().parent / "data" / "settings.json"
    if _persisted_path.exists():
        try:
            _persisted = json.loads(_persisted_path.read_text(encoding="utf-8"))
            if _persisted.get("deepseek_api_key") and not settings.deepseek_api_key:
                settings.deepseek_api_key = _persisted["deepseek_api_key"]
            if _persisted.get("deepseek_api_url"):
                settings.deepseek_api_url = _persisted["deepseek_api_url"]
        except Exception:
            pass

    app = FastAPI(title="AutoPaper Hunter", version="1.0.0")

    # CORS middleware — allow all origins for development
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Store settings on app state for access in endpoints
    app.state.settings = settings

    # Initialize stores
    app.state.metadata_store = MetadataStore(settings.metadata_path)
    app.state.dedup_store = DedupStore(settings.dedup_path)
    app.state.failed_store = FailedDownloadStore(settings.failed_downloads_path)
    app.state.subscription_store = SubscriptionStore(settings.subscriptions_path)
    app.state.task_store = TaskStore(settings.tasks_path)
    app.state.venue_tier_store = VenueTierStore(settings.venue_tiers_path)

    # Initialize services
    app.state.ws_manager = WebSocketManager()
    app.state.delivery = PaperDelivery(papers_dir=settings.papers_dir)
    app.state.cf_session = CfSessionManager()
    app.state.downloader = PdfDownloader(
        failed_store=app.state.failed_store,
        cf_session=app.state.cf_session,
    )
    app.state.oa_resolver = OAResolver()
    app.state.dblp_fetcher = DblpFetcher()
    app.state.crossref_fetcher = CrossrefFetcher()
    app.state.paper_filter = PaperFilter()
    app.state.metadata_enricher = MetadataEnricher()
    app.state.qscore_calculator = QScoreCalculator()
    app.state.paper_classifier = PaperClassifier()

    # Initialize Brain (LLM) service — only if API key is configured
    if settings.deepseek_api_key:
        app.state.brain = BrainService(
            api_key=settings.deepseek_api_key,
            base_url=settings.deepseek_api_url,
        )
    else:
        app.state.brain = None

    # Register routes
    _register_task_routes(app)
    _register_paper_routes(app)
    _register_subscription_routes(app)
    _register_websocket_routes(app)
    _register_cf_routes(app)
    _register_settings_routes(app)

    return app


# ---------------------------------------------------------------------------
# Task routes
# ---------------------------------------------------------------------------


def _register_task_routes(app: FastAPI) -> None:
    """Register task management endpoints."""

    @app.post("/api/tasks", response_model=CreateTaskResponse, status_code=201)
    async def create_task(
        request: CreateTaskRequest,
        background_tasks: BackgroundTasks,
    ) -> CreateTaskResponse:
        """Create a new fetch task (Requirement 13.2).

        Accepts venue_key/issn, keywords, research_topic, and weights.
        Creates a FetchTask, saves to TaskStore, and starts the pipeline
        in the background.
        """
        if not request.venue_key and not request.issn:
            raise HTTPException(
                status_code=400,
                detail="Either 'venue_key' or 'issn' must be provided.",
            )

        task_id = str(uuid.uuid4())
        task = FetchTask(
            id=task_id,
            venue_key=request.venue_key,
            issn=request.issn,
            keywords=request.keywords,
            research_topic=request.research_topic,
            weights=request.weights,
            created_at=datetime.now(tz=timezone.utc),
            status="pending",
        )

        task_store: TaskStore = app.state.task_store
        task_store.add(task.model_dump())

        # Start pipeline in background
        background_tasks.add_task(_run_pipeline, app, task)

        return CreateTaskResponse(id=task_id, status="pending")

    @app.get("/api/tasks")
    async def list_tasks() -> List[Dict[str, Any]]:
        """List all tasks from TaskStore."""
        task_store: TaskStore = app.state.task_store
        return task_store.load()

    @app.get("/api/tasks/{task_id}")
    async def get_task(task_id: str) -> Dict[str, Any]:
        """Get a specific task by ID."""
        task_store: TaskStore = app.state.task_store
        task = task_store.get_by_id(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail=f"Task '{task_id}' not found.")
        return task

    @app.post("/api/tasks/{task_id}/approve")
    async def approve_papers(
        task_id: str,
        request: ApproveRequest,
        background_tasks: BackgroundTasks,
    ) -> Dict[str, Any]:
        """Approve pending_review papers for a task (Requirement 4.5).

        Accepts a list of DOIs to approve. Updates their status to
        AUTO_DOWNLOAD and queues them for download.
        """
        task_store: TaskStore = app.state.task_store
        task = task_store.get_by_id(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail=f"Task '{task_id}' not found.")

        metadata_store: MetadataStore = app.state.metadata_store
        approved_count = 0

        for doi in request.dois:
            record = metadata_store.get_by_doi(doi)
            if record is None:
                continue
            # Update status to auto_download
            if record.get("status") == PaperStatus.PENDING_REVIEW.value:
                records = metadata_store.load()
                for rec in records:
                    rec_doi = rec.get("doi") or rec.get("metadata", {}).get("doi")
                    if rec_doi == doi:
                        rec["status"] = PaperStatus.AUTO_DOWNLOAD.value
                        approved_count += 1
                        break
                metadata_store.save(records)

        # Queue approved papers for download in background
        if approved_count > 0:
            background_tasks.add_task(
                _download_approved_papers, app, request.dois
            )

        return {
            "task_id": task_id,
            "approved_count": approved_count,
            "dois": request.dois,
        }


# ---------------------------------------------------------------------------
# Paper routes
# ---------------------------------------------------------------------------


def _register_paper_routes(app: FastAPI) -> None:
    """Register paper browsing endpoints."""

    @app.get("/api/papers")
    async def list_papers(
        search: Optional[str] = Query(None, description="Fuzzy match title/author"),
        venue: Optional[str] = Query(None, description="Filter by venue"),
        year: Optional[int] = Query(None, description="Filter by year"),
        min_qscore: Optional[float] = Query(None, description="Minimum Q-Score"),
        max_qscore: Optional[float] = Query(None, description="Maximum Q-Score"),
        topic_tag: Optional[str] = Query(None, description="Filter by topic tag"),
        sort_by: str = Query("qscore", description="Sort field: qscore/year/citations"),
        sort_order: str = Query("desc", description="Sort order: desc/asc"),
    ) -> List[Dict[str, Any]]:
        """List papers with search, filtering, and sorting (Requirements 14.1-14.3, 14.5).

        Supports:
        - search: fuzzy match on title and authors
        - venue: exact match on venue
        - year: exact match on year
        - min_qscore / max_qscore: Q-Score range filter
        - topic_tag: exact match on topic tag
        - sort_by: qscore (default), year, citations
        - sort_order: desc (default), asc
        """
        metadata_store: MetadataStore = app.state.metadata_store
        raw_papers = metadata_store.load()

        # Normalize flat records into nested ScoredPaper-like shape
        papers = [_normalize_paper(p) for p in raw_papers]

        # Apply search filter (Requirement 14.2)
        if search:
            search_lower = search.lower()
            papers = [
                p for p in papers
                if _matches_search(p, search_lower)
            ]

        # Apply venue filter (Requirement 14.3)
        if venue:
            venue_lower = venue.lower()
            papers = [
                p for p in papers
                if p.get("metadata", {}).get("venue", "").lower() == venue_lower
            ]

        # Apply year filter (Requirement 14.3)
        if year is not None:
            papers = [
                p for p in papers
                if p.get("metadata", {}).get("year") == year
            ]

        # Apply Q-Score range filter (Requirement 14.3)
        if min_qscore is not None:
            papers = [
                p for p in papers
                if _get_qscore_total(p) >= min_qscore
            ]
        if max_qscore is not None:
            papers = [
                p for p in papers
                if _get_qscore_total(p) <= max_qscore
            ]

        # Apply topic tag filter (Requirement 14.3)
        if topic_tag:
            papers = [
                p for p in papers
                if (p.get("topic_tag") or "") == topic_tag
            ]

        # Sort (Requirement 14.5)
        reverse = sort_order.lower() != "asc"
        if sort_by == "year":
            papers.sort(
                key=lambda p: p.get("metadata", {}).get("year", 0),
                reverse=reverse,
            )
        elif sort_by == "citations":
            papers.sort(
                key=lambda p: p.get("metadata", {}).get("citation_count", 0) or 0,
                reverse=reverse,
            )
        else:  # default: qscore
            papers.sort(key=lambda p: _get_qscore_total(p), reverse=reverse)

        return papers

    @app.post("/api/papers/batch-retry")
    async def batch_retry_downloads(
        body: BatchRetryRequest,
        background_tasks: BackgroundTasks,
    ) -> Dict[str, Any]:
        """Batch retry failed downloads with combined progress."""
        if not body.dois:
            raise HTTPException(status_code=400, detail="No DOIs provided.")

        failed_store: FailedDownloadStore = app.state.failed_store
        for doi in body.dois:
            failed_store.remove(doi)

        # Use single background task for all DOIs (combined progress)
        background_tasks.add_task(_retry_batch_papers, app, body.dois)

        return {"queued": len(body.dois), "dois": body.dois}

    @app.get("/api/papers/{doi:path}/pdf")
    async def get_paper_pdf(doi: str) -> FileResponse:
        """Return the PDF file for a paper (Requirement 14.4).

        Uses FileResponse to serve the PDF for browser preview.
        """
        metadata_store: MetadataStore = app.state.metadata_store
        record = metadata_store.get_by_doi(doi)
        if record is None:
            raise HTTPException(status_code=404, detail=f"Paper with DOI '{doi}' not found.")

        pdf_path = record.get("pdf_path", "")
        if not pdf_path or not Path(pdf_path).exists():
            raise HTTPException(
                status_code=404,
                detail=f"PDF file not found for DOI '{doi}'.",
            )

        return FileResponse(
            path=pdf_path,
            media_type="application/pdf",
            filename=record.get("filename") or Path(pdf_path).name,
        )

    @app.post("/api/papers/{doi:path}/retry")
    async def retry_download(
        doi: str,
        background_tasks: BackgroundTasks,
    ) -> Dict[str, Any]:
        """Retry a failed download (Requirement 15.5).

        Looks up the paper, re-resolves the OA link, and re-downloads.
        """
        metadata_store: MetadataStore = app.state.metadata_store
        record = metadata_store.get_by_doi(doi)

        # Also check failed downloads store
        failed_store: FailedDownloadStore = app.state.failed_store
        failed_records = failed_store.get_by_doi(doi)

        if record is None and not failed_records:
            raise HTTPException(
                status_code=404,
                detail=f"Paper with DOI '{doi}' not found in metadata or failed downloads.",
            )

        # Remove from failed downloads store
        failed_store.remove(doi)

        # Queue retry in background
        background_tasks.add_task(_retry_single_paper, app, doi)

        return {"doi": doi, "status": "retry_queued"}

    @app.post("/api/papers/{doi:path}/analyze")
    async def analyze_paper(doi: str) -> Dict[str, Any]:
        """Convert PDF to markdown and analyze relevance with LLM."""
        metadata_store: MetadataStore = app.state.metadata_store
        record = metadata_store.get_by_doi(doi)
        if record is None:
            raise HTTPException(status_code=404, detail=f"Paper '{doi}' not found.")

        pdf_path = record.get("pdf_path", "")
        if not pdf_path or not Path(pdf_path).exists():
            raise HTTPException(status_code=404, detail="PDF 文件不存在，请先下载论文。")

        # Extract markdown from PDF
        try:
            import pymupdf4llm
            md_text = pymupdf4llm.to_markdown(pdf_path)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"PDF 转换失败: {exc}")

        # Truncate to ~8000 chars for LLM context
        md_truncated = md_text[:8000] if len(md_text) > 8000 else md_text

        # Get research topic from the most recent task
        task_store: TaskStore = app.state.task_store
        tasks = task_store.load()
        research_topic = ""
        for t in reversed(tasks):
            if t.get("research_topic"):
                research_topic = t["research_topic"]
                break

        # LLM analysis
        analysis = ""
        brain: Optional[BrainService] = app.state.brain
        if brain and research_topic:
            title = record.get("title", "")
            prompt = (
                f"我的研究方向是：「{research_topic}」\n\n"
                f"以下是论文「{title}」的内容（markdown格式）：\n\n"
                f"{md_truncated}\n\n"
                "请用中文分析：\n"
                "1. 这篇论文的核心贡献是什么？（2-3句话）\n"
                "2. 与我的研究方向有什么关系？可以怎么借鉴？（3-5句话）\n"
                "3. 论文的方法论有什么值得注意的地方？（1-2句话）\n"
                "请直接回答，不要重复问题。"
            )
            try:
                analysis = await brain._call_chat_completions(prompt)
            except Exception as exc:
                logger.warning("LLM analysis failed for %s: %s", doi, exc)
                analysis = f"LLM 分析失败: {exc}"
        elif not brain:
            analysis = "未配置 LLM（需要设置 DEEPSEEK_API_KEY 环境变量）"
        elif not research_topic:
            analysis = "未设置研究方向，请在提交任务时填写「研究方向」字段"

        return {
            "doi": doi,
            "title": record.get("title", ""),
            "markdown_length": len(md_text),
            "research_topic": research_topic,
            "analysis": analysis,
        }


# ---------------------------------------------------------------------------
# Subscription routes
# ---------------------------------------------------------------------------


def _register_subscription_routes(app: FastAPI) -> None:
    """Register subscription management endpoints."""

    @app.get("/api/subscriptions")
    async def list_subscriptions() -> List[Dict[str, Any]]:
        """List all subscriptions (Requirement 15.1)."""
        sub_store: SubscriptionStore = app.state.subscription_store
        return sub_store.load()

    @app.post("/api/subscriptions", status_code=201)
    async def create_subscription(
        request: CreateSubscriptionRequest,
    ) -> Dict[str, Any]:
        """Add a new subscription (Requirement 15.2).

        Saves to SubscriptionStore.
        """
        if not request.venue_key and not request.issn:
            raise HTTPException(
                status_code=400,
                detail="Either 'venue_key' or 'issn' must be provided.",
            )

        sub_id = str(uuid.uuid4())
        subscription = Subscription(
            id=sub_id,
            venue_key=request.venue_key,
            issn=request.issn,
            keywords=request.keywords,
            research_topic=request.research_topic,
            cron_expression=request.cron_expression,
            interval_hours=request.interval_hours,
            last_updated=None,
            paper_count=0,
        )

        sub_store: SubscriptionStore = app.state.subscription_store
        sub_store.add(subscription.model_dump())

        return subscription.model_dump()

    @app.delete("/api/subscriptions/{sub_id}")
    async def delete_subscription(sub_id: str) -> Dict[str, Any]:
        """Delete a subscription (Requirement 15.3).

        Removes from SubscriptionStore but keeps downloaded papers.
        """
        sub_store: SubscriptionStore = app.state.subscription_store
        removed = sub_store.remove(sub_id)
        if not removed:
            raise HTTPException(
                status_code=404,
                detail=f"Subscription '{sub_id}' not found.",
            )
        return {"id": sub_id, "deleted": True}


# ---------------------------------------------------------------------------
# WebSocket routes
# ---------------------------------------------------------------------------


def _register_websocket_routes(app: FastAPI) -> None:
    """Register WebSocket endpoints."""

    @app.websocket("/ws/progress")
    async def websocket_progress(websocket: WebSocket) -> None:
        """WebSocket endpoint for real-time progress (Requirement 13.3).

        Clients connect here to receive task progress updates.
        """
        ws_manager: WebSocketManager = app.state.ws_manager
        await ws_manager.connect(websocket)
        try:
            while True:
                # Keep connection alive; wait for client messages
                await websocket.receive_text()
        except WebSocketDisconnect:
            ws_manager.disconnect(websocket)
        except Exception:
            ws_manager.disconnect(websocket)


# ---------------------------------------------------------------------------
# Settings routes
# ---------------------------------------------------------------------------

_SETTINGS_FILE = Path(__file__).resolve().parent / "data" / "settings.json"


def _load_persisted_settings() -> Dict[str, Any]:
    """Load persisted settings from disk."""
    if _SETTINGS_FILE.exists():
        try:
            return json.loads(_SETTINGS_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def _save_persisted_settings(data: Dict[str, Any]) -> None:
    """Save settings to disk."""
    _SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    _SETTINGS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _register_settings_routes(app: FastAPI) -> None:
    """Register settings management endpoints."""

    @app.get("/api/settings")
    async def get_settings() -> Dict[str, Any]:
        """Get current settings (API key is masked)."""
        s: Settings = app.state.settings
        key = s.deepseek_api_key
        masked = ""
        if key:
            masked = key[:4] + "****" + key[-4:] if len(key) > 8 else "****"
        return {
            "deepseek_api_key_masked": masked,
            "deepseek_api_key_set": bool(key),
            "deepseek_api_url": s.deepseek_api_url,
            "has_brain": app.state.brain is not None,
        }

    @app.put("/api/settings")
    async def update_settings(req: UpdateSettingsRequest) -> Dict[str, Any]:
        """Update settings at runtime and persist to disk."""
        s: Settings = app.state.settings
        persisted = _load_persisted_settings()

        if req.deepseek_api_key is not None:
            s.deepseek_api_key = req.deepseek_api_key
            persisted["deepseek_api_key"] = req.deepseek_api_key

        if req.deepseek_api_url is not None:
            s.deepseek_api_url = req.deepseek_api_url
            persisted["deepseek_api_url"] = req.deepseek_api_url

        _save_persisted_settings(persisted)

        # Re-initialize BrainService
        if s.deepseek_api_key:
            app.state.brain = BrainService(
                api_key=s.deepseek_api_key,
                base_url=s.deepseek_api_url,
            )
            logger.info("BrainService re-initialized with new API key")
        else:
            app.state.brain = None
            logger.info("BrainService disabled (no API key)")

        return {"ok": True, "has_brain": app.state.brain is not None}


# ---------------------------------------------------------------------------
# Cloudflare verification routes
# ---------------------------------------------------------------------------


def _register_cf_routes(app: FastAPI) -> None:
    """Register Cloudflare verification endpoints."""

    @app.get("/api/cf/status")
    async def cf_status() -> Dict[str, Any]:
        """Get current Cloudflare session status."""
        cf: CfSessionManager = app.state.cf_session
        cached = cf.get_cached_credentials("dl.acm.org")
        return {
            "status": cf.status,
            "message": cf.message,
            "has_valid_session": cached is not None and cached.is_valid,
            "expires_at": cached.expires_at if cached else None,
        }

    @app.post("/api/cf/verify")
    async def cf_verify(background_tasks: BackgroundTasks) -> Dict[str, Any]:
        """Trigger Cloudflare verification (opens browser for user)."""
        cf: CfSessionManager = app.state.cf_session
        cached = cf.get_cached_credentials("dl.acm.org")
        if cached and cached.is_valid:
            return {
                "status": "ready",
                "message": "已有有效的验证会话",
            }

        # Run verification in background so the API responds immediately
        background_tasks.add_task(_run_cf_verification, app)
        return {
            "status": "waiting",
            "message": "正在启动浏览器，请在弹出窗口中完成验证...",
        }


async def _run_cf_verification(app: FastAPI) -> None:
    """Background task to run CF verification."""
    cf: CfSessionManager = app.state.cf_session
    await cf.get_credentials("https://dl.acm.org/doi/pdf/10.1145/3613904.3642459")


# ---------------------------------------------------------------------------
# Background task helpers
# ---------------------------------------------------------------------------


async def _run_pipeline(app: FastAPI, task: FetchTask) -> None:
    """Run the paper pipeline in the background for a task."""
    task_store: TaskStore = app.state.task_store
    ws_manager: WebSocketManager = app.state.ws_manager

    # Update task status to running
    task_store.update_status(task.id, "running")

    async def progress_callback(progress: TaskProgress) -> None:
        await ws_manager.broadcast_progress(task.id, progress)

    pipeline = PaperPipeline(
        dblp_fetcher=app.state.dblp_fetcher,
        crossref_fetcher=app.state.crossref_fetcher,
        paper_filter=app.state.paper_filter,
        qscore_calculator=app.state.qscore_calculator,
        paper_classifier=app.state.paper_classifier,
        brain=app.state.brain,
        oa_resolver=app.state.oa_resolver,
        downloader=app.state.downloader,
        delivery=app.state.delivery,
        dedup_store=app.state.dedup_store,
        metadata_store=app.state.metadata_store,
        venue_tier_store=app.state.venue_tier_store,
        metadata_enricher=app.state.metadata_enricher,
        progress_callback=progress_callback,
    )

    try:
        result = await pipeline.run(task)
        # 如果没有发现任何论文，标记为 no_results 而不是 completed
        if result.discovered == 0:
            task_store.update_status(task.id, "no_results")
            logger.warning("Pipeline completed for task %s but no papers found", task.id)
        else:
            task_store.update_status(task.id, "completed")
            logger.info("Pipeline completed for task %s: %s", task.id, result)
    except Exception as exc:
        task_store.update_status(task.id, "failed")
        logger.error("Pipeline failed for task %s: %s", task.id, exc)


async def _download_approved_papers(app: FastAPI, dois: List[str]) -> None:
    """Download approved papers in the background."""
    metadata_store: MetadataStore = app.state.metadata_store
    oa_resolver: OAResolver = app.state.oa_resolver
    downloader: PdfDownloader = app.state.downloader
    delivery: PaperDelivery = app.state.delivery

    import tempfile

    for doi in dois:
        try:
            # Resolve OA link
            resolve_result = await oa_resolver.resolve(doi)
            if resolve_result.status == "paywall_locked":
                # Update status in metadata
                records = metadata_store.load()
                for rec in records:
                    rec_doi = rec.get("doi") or rec.get("metadata", {}).get("doi")
                    if rec_doi == doi:
                        rec["status"] = PaperStatus.PAYWALL_LOCKED.value
                        break
                metadata_store.save(records)
                continue

            # Download PDF
            temp_dir = Path(tempfile.gettempdir()) / "autopaper"
            temp_dir.mkdir(parents=True, exist_ok=True)
            temp_path = str(temp_dir / f"{doi.replace('/', '_')}.pdf")

            download_result = await downloader.download(
                url=resolve_result.url,
                dest_path=temp_path,
                doi=doi,
            )

            if download_result.success:
                # Update status in metadata
                records = metadata_store.load()
                for rec in records:
                    rec_doi = rec.get("doi") or rec.get("metadata", {}).get("doi")
                    if rec_doi == doi:
                        rec["status"] = PaperStatus.DOWNLOADED.value
                        rec["pdf_path"] = download_result.pdf_path
                        break
                metadata_store.save(records)
            else:
                records = metadata_store.load()
                for rec in records:
                    rec_doi = rec.get("doi") or rec.get("metadata", {}).get("doi")
                    if rec_doi == doi:
                        rec["status"] = PaperStatus.FAILED.value
                        break
                metadata_store.save(records)

        except Exception as exc:
            logger.error("Failed to download approved paper %s: %s", doi, exc)


async def _retry_single_paper(app: FastAPI, doi: str) -> None:
    """Retry downloading a single paper in the background with progress."""
    oa_resolver: OAResolver = app.state.oa_resolver
    downloader: PdfDownloader = app.state.downloader
    metadata_store: MetadataStore = app.state.metadata_store
    ws_manager: WebSocketManager = app.state.ws_manager

    import tempfile

    progress = TaskProgress(
        task_id=f"retry-{doi[:16]}",
        status="downloading",
        message=f"正在重试下载: {doi}",
        total=1,
        downloading=1,
    )
    await ws_manager.broadcast_progress(progress.task_id, progress)

    try:
        resolve_result = await oa_resolver.resolve(doi)
        if resolve_result.status == "paywall_locked":
            records = metadata_store.load()
            for rec in records:
                rec_doi = rec.get("doi") or rec.get("metadata", {}).get("doi")
                if rec_doi == doi:
                    rec["status"] = PaperStatus.PAYWALL_LOCKED.value
                    break
            metadata_store.save(records)
            progress.downloading = 0
            progress.failed = 1
            progress.status = "done"
            progress.message = f"付费墙锁定: {doi}"
            await ws_manager.broadcast_progress(progress.task_id, progress)
            return

        temp_dir = Path(tempfile.gettempdir()) / "autopaper"
        temp_dir.mkdir(parents=True, exist_ok=True)
        temp_path = str(temp_dir / f"{doi.replace('/', '_')}.pdf")

        download_result = await downloader.download(
            url=resolve_result.url,
            dest_path=temp_path,
            doi=doi,
        )

        if download_result.success:
            records = metadata_store.load()
            for rec in records:
                rec_doi = rec.get("doi") or rec.get("metadata", {}).get("doi")
                if rec_doi == doi:
                    rec["status"] = PaperStatus.DOWNLOADED.value
                    rec["pdf_path"] = download_result.pdf_path
                    break
            metadata_store.save(records)
            progress.downloading = 0
            progress.completed = 1
            progress.status = "done"
            progress.message = f"下载成功: {doi}"
        else:
            progress.downloading = 0
            progress.failed = 1
            progress.status = "done"
            progress.message = f"下载失败: {download_result.error or doi}"

        await ws_manager.broadcast_progress(progress.task_id, progress)

    except Exception as exc:
        logger.error("Retry failed for DOI %s: %s", doi, exc)
        progress.downloading = 0
        progress.failed = 1
        progress.status = "error"
        progress.message = f"重试出错: {exc}"
        await ws_manager.broadcast_progress(progress.task_id, progress)


async def _retry_batch_papers(app: FastAPI, dois: List[str]) -> None:
    """Retry downloading multiple papers with combined progress."""
    oa_resolver: OAResolver = app.state.oa_resolver
    downloader: PdfDownloader = app.state.downloader
    metadata_store: MetadataStore = app.state.metadata_store
    ws_manager: WebSocketManager = app.state.ws_manager

    import tempfile

    progress = TaskProgress(
        task_id="batch-retry",
        status="downloading",
        message=f"批量重试: 0/{len(dois)}",
        total=len(dois),
        discovered=len(dois),
    )
    await ws_manager.broadcast_progress(progress.task_id, progress)

    for i, doi in enumerate(dois):
        progress.downloading = 1
        progress.message = f"正在下载 ({i+1}/{len(dois)}): {doi[:30]}"
        await ws_manager.broadcast_progress(progress.task_id, progress)

        try:
            resolve_result = await oa_resolver.resolve(doi)
            if resolve_result.status == "paywall_locked":
                _update_paper_status(metadata_store, doi, PaperStatus.PAYWALL_LOCKED.value)
                progress.downloading = 0
                progress.failed += 1
                continue

            temp_dir = Path(tempfile.gettempdir()) / "autopaper"
            temp_dir.mkdir(parents=True, exist_ok=True)
            temp_path = str(temp_dir / f"{doi.replace('/', '_')}.pdf")

            download_result = await downloader.download(
                url=resolve_result.url,
                dest_path=temp_path,
                doi=doi,
            )

            progress.downloading = 0
            if download_result.success:
                _update_paper_status(metadata_store, doi, PaperStatus.DOWNLOADED.value, download_result.pdf_path)
                progress.completed += 1
            else:
                progress.failed += 1

        except Exception as exc:
            logger.error("Batch retry failed for DOI %s: %s", doi, exc)
            progress.downloading = 0
            progress.failed += 1

        await ws_manager.broadcast_progress(progress.task_id, progress)

    progress.status = "done"
    progress.message = f"批量重试完成: {progress.completed} 成功, {progress.failed} 失败"
    await ws_manager.broadcast_progress(progress.task_id, progress)


def _update_paper_status(metadata_store: MetadataStore, doi: str, status: str, pdf_path: Optional[str] = None) -> None:
    """Helper to update a paper's status in metadata store."""
    records = metadata_store.load()
    for rec in records:
        rec_doi = rec.get("doi") or rec.get("metadata", {}).get("doi")
        if rec_doi == doi:
            rec["status"] = status
            if pdf_path:
                rec["pdf_path"] = pdf_path
            break
    metadata_store.save(records)


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------


def _normalize_paper(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize a flat metadata record into the nested ScoredPaper shape.

    The frontend expects ``{ metadata: {...}, qscore: {...}, status, ... }``
    but ``save_metadata`` stores a flat dict.  This function bridges the gap.
    If the record is already nested (has a ``metadata`` key that is a dict),
    it is returned as-is.
    """
    if isinstance(raw.get("metadata"), dict):
        return raw  # already nested

    return {
        "metadata": {
            "doi": raw.get("doi", ""),
            "title": raw.get("title", ""),
            "authors": raw.get("authors", []),
            "year": raw.get("year", 0),
            "venue": raw.get("venue", ""),
            "source": raw.get("source", ""),
            "abstract": raw.get("abstract"),
            "citation_count": raw.get("citation_count"),
        },
        "qscore": raw.get("qscore", {"relevance": 0, "citation_normalized": 0, "recency": 0, "venue": 0, "total": 0}),
        "status": raw.get("status", ""),
        "relevance_reason": raw.get("relevance_reason"),
        "summary": raw.get("summary"),
        "topic_tag": raw.get("topic_tag"),
        "pdf_path": raw.get("pdf_path"),
        "filename": raw.get("filename"),
    }


def _matches_search(paper: Dict[str, Any], search_lower: str) -> bool:
    """Check if a paper matches a search query (fuzzy match on title/authors).

    Requirement 14.2: fuzzy match on title and authors.
    """
    meta = paper.get("metadata", {})
    title = meta.get("title", "").lower()
    if search_lower in title:
        return True

    authors = meta.get("authors", [])
    if isinstance(authors, list):
        for author in authors:
            if isinstance(author, str) and search_lower in author.lower():
                return True

    return False


def _get_qscore_total(paper: Dict[str, Any]) -> float:
    """Extract the Q-Score total from a paper record."""
    qscore = paper.get("qscore")
    if isinstance(qscore, dict):
        return qscore.get("total", 0.0)
    return 0.0


# ---------------------------------------------------------------------------
# Default app instance
# ---------------------------------------------------------------------------

app = create_app()
