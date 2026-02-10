"""Tests for the PaperScheduler.

Covers:
- Scheduler initialization
- Subscription processing (creates correct FetchTasks)
- Update log writing after completion
- Error handling (subscription processing failure)
- Start/stop lifecycle
- _is_due logic for cron and interval schedules
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from backend.models import FetchTask, Subscription
from backend.pipeline import PipelineResult
from backend.scheduler import PaperScheduler
from backend.storage import SubscriptionStore, UpdateLogStore
from backend.websocket_manager import WebSocketManager


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def tmp_data_dir(tmp_path: Path) -> Path:
    """Create a temporary data directory."""
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    return data_dir


@pytest.fixture
def subscription_store(tmp_data_dir: Path) -> SubscriptionStore:
    return SubscriptionStore(tmp_data_dir / "subscriptions.json")


@pytest.fixture
def update_log_store(tmp_data_dir: Path) -> UpdateLogStore:
    return UpdateLogStore(tmp_data_dir / "update_log.json")


@pytest.fixture
def ws_manager() -> WebSocketManager:
    """Return a WebSocketManager with broadcast_json mocked."""
    mgr = WebSocketManager()
    mgr.broadcast_json = AsyncMock()  # type: ignore[method-assign]
    return mgr


def _make_pipeline_result(
    task_id: str = "test",
    discovered: int = 5,
    after_dedup: int = 3,
    downloaded: int = 2,
    errors: List[str] | None = None,
) -> PipelineResult:
    """Helper to build a PipelineResult."""
    return PipelineResult(
        task_id=task_id,
        discovered=discovered,
        after_dedup=after_dedup,
        downloaded=downloaded,
        errors=errors or [],
    )


def _make_subscription(
    sub_id: str = "sub-1",
    venue_key: str | None = "conf/chi/chi2024",
    issn: str | None = None,
    cron_expression: str | None = None,
    interval_hours: int | None = 24,
    last_updated: datetime | None = None,
) -> Dict[str, Any]:
    """Helper to build a raw subscription dict."""
    sub = Subscription(
        id=sub_id,
        venue_key=venue_key,
        issn=issn,
        keywords=["HCI"],
        research_topic="Human-Computer Interaction",
        cron_expression=cron_expression,
        interval_hours=interval_hours,
        last_updated=last_updated,
        paper_count=0,
    )
    return sub.model_dump()


# ---------------------------------------------------------------------------
# Tests: Initialization
# ---------------------------------------------------------------------------


class TestSchedulerInit:
    """Test PaperScheduler initialization."""

    def test_init_sets_attributes(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
    ) -> None:
        factory = MagicMock()
        scheduler = PaperScheduler(
            subscription_store=subscription_store,
            update_log_store=update_log_store,
            pipeline_factory=factory,
            ws_manager=None,
        )
        assert scheduler._subscription_store is subscription_store
        assert scheduler._update_log_store is update_log_store
        assert scheduler._pipeline_factory is factory
        assert scheduler._ws_manager is None
        assert scheduler.running is False

    def test_init_with_ws_manager(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
        ws_manager: WebSocketManager,
    ) -> None:
        scheduler = PaperScheduler(
            subscription_store=subscription_store,
            update_log_store=update_log_store,
            pipeline_factory=MagicMock(),
            ws_manager=ws_manager,
        )
        assert scheduler._ws_manager is ws_manager


# ---------------------------------------------------------------------------
# Tests: Start / Stop lifecycle
# ---------------------------------------------------------------------------


class TestSchedulerLifecycle:
    """Test start/stop lifecycle.

    AsyncIOScheduler.start() requires a running event loop, so these
    tests must be async.
    """

    @pytest.mark.asyncio
    async def test_start_sets_running(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
    ) -> None:
        scheduler = PaperScheduler(
            subscription_store=subscription_store,
            update_log_store=update_log_store,
            pipeline_factory=MagicMock(),
        )
        scheduler.start()
        assert scheduler.running is True
        assert scheduler._scheduler is not None
        # Cleanup
        scheduler.stop()

    @pytest.mark.asyncio
    async def test_stop_clears_running(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
    ) -> None:
        scheduler = PaperScheduler(
            subscription_store=subscription_store,
            update_log_store=update_log_store,
            pipeline_factory=MagicMock(),
        )
        scheduler.start()
        scheduler.stop()
        assert scheduler.running is False
        assert scheduler._scheduler is None

    @pytest.mark.asyncio
    async def test_start_when_already_running(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
    ) -> None:
        scheduler = PaperScheduler(
            subscription_store=subscription_store,
            update_log_store=update_log_store,
            pipeline_factory=MagicMock(),
        )
        scheduler.start()
        # Starting again should not raise
        scheduler.start()
        assert scheduler.running is True
        scheduler.stop()

    def test_stop_when_not_running(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
    ) -> None:
        scheduler = PaperScheduler(
            subscription_store=subscription_store,
            update_log_store=update_log_store,
            pipeline_factory=MagicMock(),
        )
        # Stopping when not started should not raise
        scheduler.stop()
        assert scheduler.running is False


# ---------------------------------------------------------------------------
# Tests: _is_due logic
# ---------------------------------------------------------------------------


class TestIsDue:
    """Test the _is_due method for various schedule configurations."""

    def _make_scheduler(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
    ) -> PaperScheduler:
        return PaperScheduler(
            subscription_store=subscription_store,
            update_log_store=update_log_store,
            pipeline_factory=MagicMock(),
        )

    def test_no_schedule_configured(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
    ) -> None:
        """Subscription with no cron or interval should not be due."""
        scheduler = self._make_scheduler(subscription_store, update_log_store)
        sub = Subscription(
            id="s1",
            venue_key="conf/chi/chi2024",
            cron_expression=None,
            interval_hours=None,
            last_updated=None,
        )
        assert scheduler._is_due(sub) is False

    def test_never_updated_with_interval(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
    ) -> None:
        """Subscription never updated should always be due."""
        scheduler = self._make_scheduler(subscription_store, update_log_store)
        sub = Subscription(
            id="s1",
            venue_key="conf/chi/chi2024",
            interval_hours=24,
            last_updated=None,
        )
        assert scheduler._is_due(sub) is True

    def test_never_updated_with_cron(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
    ) -> None:
        """Subscription never updated with cron should always be due."""
        scheduler = self._make_scheduler(subscription_store, update_log_store)
        sub = Subscription(
            id="s1",
            venue_key="conf/chi/chi2024",
            cron_expression="0 8 * * *",
            last_updated=None,
        )
        assert scheduler._is_due(sub) is True

    def test_interval_not_elapsed(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
    ) -> None:
        """Subscription updated recently should not be due."""
        scheduler = self._make_scheduler(subscription_store, update_log_store)
        sub = Subscription(
            id="s1",
            venue_key="conf/chi/chi2024",
            interval_hours=24,
            last_updated=datetime.now(tz=timezone.utc) - timedelta(hours=1),
        )
        assert scheduler._is_due(sub) is False

    def test_interval_elapsed(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
    ) -> None:
        """Subscription updated long ago should be due."""
        scheduler = self._make_scheduler(subscription_store, update_log_store)
        sub = Subscription(
            id="s1",
            venue_key="conf/chi/chi2024",
            interval_hours=24,
            last_updated=datetime.now(tz=timezone.utc) - timedelta(hours=25),
        )
        assert scheduler._is_due(sub) is True

    def test_invalid_cron_expression(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
    ) -> None:
        """Invalid cron expression should return False (not crash)."""
        scheduler = self._make_scheduler(subscription_store, update_log_store)
        sub = Subscription(
            id="s1",
            venue_key="conf/chi/chi2024",
            cron_expression="INVALID CRON",
            last_updated=datetime.now(tz=timezone.utc) - timedelta(hours=25),
        )
        assert scheduler._is_due(sub) is False


# ---------------------------------------------------------------------------
# Tests: Subscription processing (tick)
# ---------------------------------------------------------------------------


class TestTick:
    """Test the tick method — subscription processing."""

    @pytest.mark.asyncio
    async def test_tick_no_subscriptions(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
    ) -> None:
        """Tick with no subscriptions should produce no log entries."""
        scheduler = PaperScheduler(
            subscription_store=subscription_store,
            update_log_store=update_log_store,
            pipeline_factory=MagicMock(),
        )
        entries = await scheduler.tick()
        assert entries == []
        assert update_log_store.load() == []

    @pytest.mark.asyncio
    async def test_tick_processes_due_subscription(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
        ws_manager: WebSocketManager,
    ) -> None:
        """Tick should process a subscription that is due and write a log entry."""
        # Add a subscription that is due (never updated, has interval)
        sub_data = _make_subscription(interval_hours=24, last_updated=None)
        subscription_store.add(sub_data)

        # Mock pipeline
        mock_pipeline = AsyncMock()
        mock_pipeline.run = AsyncMock(
            return_value=_make_pipeline_result(discovered=10, after_dedup=5, downloaded=3)
        )
        factory = MagicMock(return_value=mock_pipeline)

        scheduler = PaperScheduler(
            subscription_store=subscription_store,
            update_log_store=update_log_store,
            pipeline_factory=factory,
            ws_manager=ws_manager,
        )

        entries = await scheduler.tick()

        # Should have one log entry
        assert len(entries) == 1
        entry = entries[0]
        assert entry["subscription_id"] == "sub-1"
        assert entry["new_count"] == 5
        assert entry["status"] == "success"
        assert "timestamp" in entry

        # Log should be persisted
        persisted = update_log_store.load()
        assert len(persisted) == 1
        assert persisted[0]["subscription_id"] == "sub-1"

        # Pipeline factory should have been called
        factory.assert_called_once()
        mock_pipeline.run.assert_called_once()

        # FetchTask should have correct venue_key
        call_args = mock_pipeline.run.call_args
        fetch_task: FetchTask = call_args[0][0]
        assert fetch_task.venue_key == "conf/chi/chi2024"
        assert fetch_task.keywords == ["HCI"]

    @pytest.mark.asyncio
    async def test_tick_skips_not_due_subscription(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
    ) -> None:
        """Tick should skip subscriptions that are not due."""
        # Recently updated subscription
        sub_data = _make_subscription(
            interval_hours=24,
            last_updated=datetime.now(tz=timezone.utc) - timedelta(hours=1),
        )
        subscription_store.add(sub_data)

        factory = MagicMock()
        scheduler = PaperScheduler(
            subscription_store=subscription_store,
            update_log_store=update_log_store,
            pipeline_factory=factory,
        )

        entries = await scheduler.tick()
        assert entries == []
        factory.assert_not_called()

    @pytest.mark.asyncio
    async def test_tick_skips_no_schedule_subscription(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
    ) -> None:
        """Tick should skip subscriptions with no schedule configured."""
        sub_data = _make_subscription(
            cron_expression=None, interval_hours=None, last_updated=None
        )
        subscription_store.add(sub_data)

        factory = MagicMock()
        scheduler = PaperScheduler(
            subscription_store=subscription_store,
            update_log_store=update_log_store,
            pipeline_factory=factory,
        )

        entries = await scheduler.tick()
        assert entries == []
        factory.assert_not_called()

    @pytest.mark.asyncio
    async def test_tick_creates_correct_fetch_task_for_issn(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
    ) -> None:
        """FetchTask should use issn when venue_key is not set."""
        sub_data = _make_subscription(
            venue_key=None,
            issn="1234-5678",
            interval_hours=1,
            last_updated=None,
        )
        subscription_store.add(sub_data)

        mock_pipeline = AsyncMock()
        mock_pipeline.run = AsyncMock(
            return_value=_make_pipeline_result(discovered=2, after_dedup=2, downloaded=1)
        )
        factory = MagicMock(return_value=mock_pipeline)

        scheduler = PaperScheduler(
            subscription_store=subscription_store,
            update_log_store=update_log_store,
            pipeline_factory=factory,
        )

        await scheduler.tick()

        call_args = mock_pipeline.run.call_args
        fetch_task: FetchTask = call_args[0][0]
        assert fetch_task.issn == "1234-5678"
        assert fetch_task.venue_key is None


# ---------------------------------------------------------------------------
# Tests: Update log writing
# ---------------------------------------------------------------------------


class TestUpdateLog:
    """Test that update log entries are correctly written."""

    @pytest.mark.asyncio
    async def test_log_entry_contains_required_fields(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
    ) -> None:
        """Log entry must contain timestamp, new_count, and status (Req 8.4)."""
        sub_data = _make_subscription(interval_hours=1, last_updated=None)
        subscription_store.add(sub_data)

        mock_pipeline = AsyncMock()
        mock_pipeline.run = AsyncMock(
            return_value=_make_pipeline_result(discovered=3, after_dedup=2, downloaded=1)
        )
        factory = MagicMock(return_value=mock_pipeline)

        scheduler = PaperScheduler(
            subscription_store=subscription_store,
            update_log_store=update_log_store,
            pipeline_factory=factory,
        )

        entries = await scheduler.tick()
        assert len(entries) == 1

        entry = entries[0]
        assert "timestamp" in entry
        assert "new_count" in entry
        assert "status" in entry
        assert entry["new_count"] == 2
        assert entry["status"] == "success"

    @pytest.mark.asyncio
    async def test_log_persisted_to_store(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
    ) -> None:
        """Log entries should be persisted in UpdateLogStore."""
        sub_data = _make_subscription(interval_hours=1, last_updated=None)
        subscription_store.add(sub_data)

        mock_pipeline = AsyncMock()
        mock_pipeline.run = AsyncMock(
            return_value=_make_pipeline_result(discovered=5, after_dedup=3, downloaded=2)
        )
        factory = MagicMock(return_value=mock_pipeline)

        scheduler = PaperScheduler(
            subscription_store=subscription_store,
            update_log_store=update_log_store,
            pipeline_factory=factory,
        )

        await scheduler.tick()

        persisted = update_log_store.load()
        assert len(persisted) == 1
        assert persisted[0]["new_count"] == 3

    @pytest.mark.asyncio
    async def test_multiple_ticks_accumulate_logs(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
    ) -> None:
        """Multiple ticks should accumulate log entries."""
        sub_data = _make_subscription(interval_hours=1, last_updated=None)
        subscription_store.add(sub_data)

        mock_pipeline = AsyncMock()
        mock_pipeline.run = AsyncMock(
            return_value=_make_pipeline_result(discovered=1, after_dedup=1, downloaded=0)
        )
        factory = MagicMock(return_value=mock_pipeline)

        scheduler = PaperScheduler(
            subscription_store=subscription_store,
            update_log_store=update_log_store,
            pipeline_factory=factory,
        )

        # First tick
        await scheduler.tick()
        # The subscription is now updated, so we need to reset last_updated
        # to make it due again for the second tick
        records = subscription_store.load()
        records[0]["last_updated"] = None
        subscription_store.save(records)

        # Second tick
        await scheduler.tick()

        persisted = update_log_store.load()
        assert len(persisted) == 2


# ---------------------------------------------------------------------------
# Tests: Error handling
# ---------------------------------------------------------------------------


class TestErrorHandling:
    """Test error handling during subscription processing."""

    @pytest.mark.asyncio
    async def test_pipeline_failure_logs_error(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
    ) -> None:
        """Pipeline failure should produce a log entry with status=failed."""
        sub_data = _make_subscription(interval_hours=1, last_updated=None)
        subscription_store.add(sub_data)

        mock_pipeline = AsyncMock()
        mock_pipeline.run = AsyncMock(side_effect=RuntimeError("API timeout"))
        factory = MagicMock(return_value=mock_pipeline)

        scheduler = PaperScheduler(
            subscription_store=subscription_store,
            update_log_store=update_log_store,
            pipeline_factory=factory,
        )

        entries = await scheduler.tick()
        assert len(entries) == 1
        assert entries[0]["status"] == "failed"
        assert entries[0]["new_count"] == 0
        assert "errors" in entries[0]
        assert "API timeout" in entries[0]["errors"][0]

    @pytest.mark.asyncio
    async def test_pipeline_failure_still_updates_subscription(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
    ) -> None:
        """Even on failure, subscription last_updated should be set."""
        sub_data = _make_subscription(interval_hours=1, last_updated=None)
        subscription_store.add(sub_data)

        mock_pipeline = AsyncMock()
        mock_pipeline.run = AsyncMock(side_effect=RuntimeError("fail"))
        factory = MagicMock(return_value=mock_pipeline)

        scheduler = PaperScheduler(
            subscription_store=subscription_store,
            update_log_store=update_log_store,
            pipeline_factory=factory,
        )

        await scheduler.tick()

        records = subscription_store.load()
        assert records[0]["last_updated"] is not None

    @pytest.mark.asyncio
    async def test_invalid_subscription_record_skipped(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
    ) -> None:
        """Invalid subscription records should be skipped without crashing."""
        # Write an invalid record directly
        subscription_store.save([{"invalid": "data"}])

        scheduler = PaperScheduler(
            subscription_store=subscription_store,
            update_log_store=update_log_store,
            pipeline_factory=MagicMock(),
        )

        entries = await scheduler.tick()
        assert entries == []


# ---------------------------------------------------------------------------
# Tests: WebSocket notification
# ---------------------------------------------------------------------------


class TestWebSocketNotification:
    """Test WebSocket broadcast on new papers."""

    @pytest.mark.asyncio
    async def test_broadcasts_when_new_papers_found(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
        ws_manager: WebSocketManager,
    ) -> None:
        """Should broadcast via WebSocket when new papers are found."""
        sub_data = _make_subscription(interval_hours=1, last_updated=None)
        subscription_store.add(sub_data)

        mock_pipeline = AsyncMock()
        mock_pipeline.run = AsyncMock(
            return_value=_make_pipeline_result(discovered=5, after_dedup=3, downloaded=2)
        )
        factory = MagicMock(return_value=mock_pipeline)

        scheduler = PaperScheduler(
            subscription_store=subscription_store,
            update_log_store=update_log_store,
            pipeline_factory=factory,
            ws_manager=ws_manager,
        )

        await scheduler.tick()

        ws_manager.broadcast_json.assert_called_once()
        call_data = ws_manager.broadcast_json.call_args[0][0]
        assert call_data["type"] == "subscription_update"
        assert call_data["new_papers"] == 3
        assert call_data["downloaded"] == 2

    @pytest.mark.asyncio
    async def test_no_broadcast_when_no_new_papers(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
        ws_manager: WebSocketManager,
    ) -> None:
        """Should NOT broadcast when no new papers are found."""
        sub_data = _make_subscription(interval_hours=1, last_updated=None)
        subscription_store.add(sub_data)

        mock_pipeline = AsyncMock()
        mock_pipeline.run = AsyncMock(
            return_value=_make_pipeline_result(discovered=5, after_dedup=0, downloaded=0)
        )
        factory = MagicMock(return_value=mock_pipeline)

        scheduler = PaperScheduler(
            subscription_store=subscription_store,
            update_log_store=update_log_store,
            pipeline_factory=factory,
            ws_manager=ws_manager,
        )

        await scheduler.tick()

        ws_manager.broadcast_json.assert_not_called()

    @pytest.mark.asyncio
    async def test_no_ws_manager_does_not_crash(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
    ) -> None:
        """Scheduler without ws_manager should work fine."""
        sub_data = _make_subscription(interval_hours=1, last_updated=None)
        subscription_store.add(sub_data)

        mock_pipeline = AsyncMock()
        mock_pipeline.run = AsyncMock(
            return_value=_make_pipeline_result(discovered=5, after_dedup=3, downloaded=2)
        )
        factory = MagicMock(return_value=mock_pipeline)

        scheduler = PaperScheduler(
            subscription_store=subscription_store,
            update_log_store=update_log_store,
            pipeline_factory=factory,
            ws_manager=None,
        )

        # Should not raise
        entries = await scheduler.tick()
        assert len(entries) == 1


# ---------------------------------------------------------------------------
# Tests: Subscription update after processing
# ---------------------------------------------------------------------------


class TestSubscriptionUpdate:
    """Test that subscriptions are updated after processing."""

    @pytest.mark.asyncio
    async def test_last_updated_set_after_tick(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
    ) -> None:
        """Subscription last_updated should be set after processing."""
        sub_data = _make_subscription(interval_hours=1, last_updated=None)
        subscription_store.add(sub_data)

        mock_pipeline = AsyncMock()
        mock_pipeline.run = AsyncMock(
            return_value=_make_pipeline_result(discovered=2, after_dedup=2, downloaded=1)
        )
        factory = MagicMock(return_value=mock_pipeline)

        scheduler = PaperScheduler(
            subscription_store=subscription_store,
            update_log_store=update_log_store,
            pipeline_factory=factory,
        )

        await scheduler.tick()

        records = subscription_store.load()
        assert records[0]["last_updated"] is not None

    @pytest.mark.asyncio
    async def test_paper_count_incremented(
        self,
        subscription_store: SubscriptionStore,
        update_log_store: UpdateLogStore,
    ) -> None:
        """Subscription paper_count should be incremented by new_count."""
        sub_data = _make_subscription(interval_hours=1, last_updated=None)
        subscription_store.add(sub_data)

        mock_pipeline = AsyncMock()
        mock_pipeline.run = AsyncMock(
            return_value=_make_pipeline_result(discovered=10, after_dedup=7, downloaded=5)
        )
        factory = MagicMock(return_value=mock_pipeline)

        scheduler = PaperScheduler(
            subscription_store=subscription_store,
            update_log_store=update_log_store,
            pipeline_factory=factory,
        )

        await scheduler.tick()

        records = subscription_store.load()
        assert records[0]["paper_count"] == 7
