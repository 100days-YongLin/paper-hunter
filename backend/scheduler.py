"""Scheduled polling for AutoPaper Hunter subscriptions.

Uses APScheduler's AsyncIOScheduler to periodically check subscriptions
for new papers. Supports both cron expressions and simple interval (hours)
configuration.

On each tick the scheduler:
1. Iterates over all subscriptions from SubscriptionStore.
2. Creates a FetchTask for each subscription.
3. Runs the PaperPipeline for each task.
4. Writes an update log entry to UpdateLogStore.
5. Broadcasts new-paper notifications via WebSocketManager.

Requirements: 8.1 (scheduled polling), 8.2 (incremental fetch), 8.4 (update log), 9.1 (delivery)
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from backend.models import FetchTask, Subscription, TaskProgress
from backend.pipeline import PaperPipeline, PipelineResult
from backend.storage import SubscriptionStore, UpdateLogStore
from backend.websocket_manager import WebSocketManager

logger = logging.getLogger(__name__)

# Type alias for a factory that creates a configured PaperPipeline.
PipelineFactory = Callable[[], PaperPipeline]


class PaperScheduler:
    """Scheduled polling of subscriptions for new papers.

    Parameters
    ----------
    subscription_store:
        Store for reading/updating subscription records.
    update_log_store:
        Store for writing update log entries after each poll.
    pipeline_factory:
        A callable that returns a fully-configured ``PaperPipeline`` instance.
        Called once per scheduler tick so each run gets a fresh pipeline.
    ws_manager:
        WebSocketManager for broadcasting new-paper notifications.
    """

    def __init__(
        self,
        *,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
        pipeline_factory: PipelineFactory,
        ws_manager: Optional[WebSocketManager] = None,
    ) -> None:
        self._subscription_store = subscription_store
        self._update_log_store = update_log_store
        self._pipeline_factory = pipeline_factory
        self._ws_manager = ws_manager
        self._scheduler: Optional[AsyncIOScheduler] = None
        self._running = False

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @property
    def running(self) -> bool:
        """Whether the scheduler is currently running."""
        return self._running

    def start(self) -> None:
        """Start the scheduler.

        Creates an ``AsyncIOScheduler``, adds a single job that runs
        ``_tick`` at a fixed interval (default: every 60 minutes), and
        starts the scheduler.

        Individual subscription schedules (cron / interval) are evaluated
        inside ``_tick`` by comparing ``last_updated`` against the
        subscription's configured interval.
        """
        if self._running:
            logger.warning("Scheduler is already running.")
            return

        self._scheduler = AsyncIOScheduler()
        # Master tick every 60 minutes — checks all subscriptions
        self._scheduler.add_job(
            self._tick,
            trigger=IntervalTrigger(minutes=60),
            id="master_tick",
            replace_existing=True,
        )
        self._scheduler.start()
        self._running = True
        logger.info("PaperScheduler started.")

    def stop(self) -> None:
        """Stop the scheduler gracefully."""
        if not self._running or self._scheduler is None:
            logger.warning("Scheduler is not running.")
            return

        self._scheduler.shutdown(wait=False)
        self._scheduler = None
        self._running = False
        logger.info("PaperScheduler stopped.")

    async def tick(self) -> List[Dict[str, Any]]:
        """Public wrapper around ``_tick`` for manual / test invocation.

        Returns a list of update-log entries produced during this tick.
        """
        return await self._tick()

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    async def _tick(self) -> List[Dict[str, Any]]:
        """Process all subscriptions that are due for an update.

        Returns
        -------
        list[dict]
            The update-log entries written during this tick.
        """
        subscriptions_raw = self._subscription_store.load()
        log_entries: List[Dict[str, Any]] = []

        for sub_raw in subscriptions_raw:
            try:
                sub = Subscription(**sub_raw)
            except Exception as exc:
                logger.error("Invalid subscription record, skipping: %s", exc)
                continue

            if not self._is_due(sub):
                continue

            log_entry = await self._process_subscription(sub)
            log_entries.append(log_entry)

        return log_entries

    def _is_due(self, sub: Subscription) -> bool:
        """Determine whether a subscription should be polled now.

        A subscription is due if:
        - It has never been updated (``last_updated`` is None), OR
        - It has a ``cron_expression`` and the cron schedule indicates it
          should have fired since ``last_updated``, OR
        - It has ``interval_hours`` and at least that many hours have
          elapsed since ``last_updated``.

        If neither ``cron_expression`` nor ``interval_hours`` is set the
        subscription is skipped (no schedule configured).
        """
        now = datetime.now(tz=timezone.utc)

        # No schedule configured → skip
        if not sub.cron_expression and not sub.interval_hours:
            return False

        # Never updated → always due
        if sub.last_updated is None:
            return True

        last = sub.last_updated
        # Ensure timezone-aware comparison
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)

        if sub.interval_hours is not None:
            elapsed_hours = (now - last).total_seconds() / 3600
            return elapsed_hours >= sub.interval_hours

        if sub.cron_expression is not None:
            try:
                trigger = CronTrigger.from_crontab(sub.cron_expression)
                next_fire = trigger.get_next_fire_time(None, last)
                if next_fire is not None and next_fire <= now:
                    return True
            except Exception as exc:
                logger.error(
                    "Invalid cron expression '%s' for subscription %s: %s",
                    sub.cron_expression,
                    sub.id,
                    exc,
                )
                return False

        return False

    async def _process_subscription(
        self, sub: Subscription
    ) -> Dict[str, Any]:
        """Run the pipeline for a single subscription and log the result.

        Steps:
        1. Build a ``FetchTask`` from the subscription.
        2. Run the pipeline.
        3. Update the subscription's ``last_updated`` and ``paper_count``.
        4. Write an update-log entry.
        5. Broadcast a WebSocket notification if new papers were found.

        Returns the update-log entry dict.
        """
        task = self._build_fetch_task(sub)
        now_iso = datetime.now(tz=timezone.utc).isoformat()

        try:
            pipeline = self._pipeline_factory()
            result: PipelineResult = await pipeline.run(task)
            new_count = result.discovered - (result.discovered - result.after_dedup) if result.after_dedup > 0 else result.discovered
            # new_count is the number of papers that passed dedup (truly new)
            new_count = result.after_dedup
            status = "success"
            errors = result.errors
        except Exception as exc:
            logger.error(
                "Pipeline failed for subscription %s: %s", sub.id, exc
            )
            new_count = 0
            status = "failed"
            errors = [str(exc)]
            result = None  # type: ignore[assignment]

        # Build log entry
        log_entry: Dict[str, Any] = {
            "timestamp": now_iso,
            "subscription_id": sub.id,
            "new_count": new_count,
            "status": status,
        }
        if errors:
            log_entry["errors"] = errors

        # Persist log entry
        self._update_log_store.add(log_entry)

        # Update subscription record
        self._update_subscription(sub, new_count, now_iso)

        # Broadcast notification via WebSocket
        if self._ws_manager is not None and new_count > 0:
            downloaded_count = result.downloaded if result else 0
            await self._broadcast_update(sub, new_count, downloaded_count)

        return log_entry

    def _build_fetch_task(self, sub: Subscription) -> FetchTask:
        """Create a ``FetchTask`` from a subscription."""
        return FetchTask(
            id=f"sub-{sub.id}-{uuid.uuid4().hex[:8]}",
            venue_key=sub.venue_key,
            issn=sub.issn,
            keywords=sub.keywords,
            research_topic=sub.research_topic,
            created_at=datetime.now(tz=timezone.utc),
            status="pending",
        )

    def _update_subscription(
        self, sub: Subscription, new_count: int, now_iso: str
    ) -> None:
        """Update the subscription's ``last_updated`` and ``paper_count``."""
        records = self._subscription_store.load()
        for rec in records:
            if rec.get("id") == sub.id:
                rec["last_updated"] = now_iso
                rec["paper_count"] = rec.get("paper_count", 0) + new_count
                break
        self._subscription_store.save(records)

    async def _broadcast_update(
        self, sub: Subscription, new_count: int, downloaded_count: int
    ) -> None:
        """Broadcast a new-paper notification via WebSocket (Requirement 8.3)."""
        if self._ws_manager is None:
            return

        data = {
            "type": "subscription_update",
            "subscription_id": sub.id,
            "venue_key": sub.venue_key,
            "issn": sub.issn,
            "new_papers": new_count,
            "downloaded": downloaded_count,
        }
        try:
            await self._ws_manager.broadcast_json(data)
        except Exception as exc:
            logger.warning("Failed to broadcast subscription update: %s", exc)
