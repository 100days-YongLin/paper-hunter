"""Tests for backend.websocket_manager — WebSocketManager.

Covers:
- Connection tracking (connect/disconnect)
- Broadcasting to multiple clients
- Handling disconnected clients during broadcast
- Empty connections (no error on broadcast)
- Progress data serialization

Requirements: 8.3, 13.3
"""

from __future__ import annotations

from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from backend.models import TaskProgress
from backend.websocket_manager import WebSocketManager


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_mock_websocket(*, fail_send: bool = False) -> AsyncMock:
    """Create a mock WebSocket object.

    Parameters
    ----------
    fail_send:
        If True, ``send_json`` will raise an exception to simulate
        a disconnected client.
    """
    ws = AsyncMock()
    ws.accept = AsyncMock()
    if fail_send:
        ws.send_json = AsyncMock(side_effect=Exception("Connection closed"))
    else:
        ws.send_json = AsyncMock()
    return ws


def _make_progress(
    task_id: str = "task-001",
    discovered: int = 10,
    downloading: int = 2,
    completed: int = 5,
    failed: int = 1,
    total: int = 10,
) -> TaskProgress:
    """Create a TaskProgress instance for testing."""
    return TaskProgress(
        task_id=task_id,
        discovered=discovered,
        downloading=downloading,
        completed=completed,
        failed=failed,
        total=total,
    )


# ===========================================================================
# Test: Connection tracking
# ===========================================================================


class TestConnectionTracking:
    """WebSocketManager should correctly track connect/disconnect."""

    @pytest.mark.asyncio
    async def test_connect_accepts_and_tracks(self):
        """connect() should call accept() and add the websocket to active connections."""
        manager = WebSocketManager()
        ws = _make_mock_websocket()

        await manager.connect(ws)

        ws.accept.assert_called_once()
        assert ws in manager.active_connections
        assert len(manager.active_connections) == 1

    @pytest.mark.asyncio
    async def test_connect_multiple_clients(self):
        """Multiple clients should all be tracked."""
        manager = WebSocketManager()
        ws1 = _make_mock_websocket()
        ws2 = _make_mock_websocket()
        ws3 = _make_mock_websocket()

        await manager.connect(ws1)
        await manager.connect(ws2)
        await manager.connect(ws3)

        assert len(manager.active_connections) == 3
        assert ws1 in manager.active_connections
        assert ws2 in manager.active_connections
        assert ws3 in manager.active_connections

    @pytest.mark.asyncio
    async def test_disconnect_removes_client(self):
        """disconnect() should remove the websocket from active connections."""
        manager = WebSocketManager()
        ws = _make_mock_websocket()

        await manager.connect(ws)
        assert len(manager.active_connections) == 1

        manager.disconnect(ws)
        assert len(manager.active_connections) == 0
        assert ws not in manager.active_connections

    @pytest.mark.asyncio
    async def test_disconnect_untracked_client_no_error(self):
        """Disconnecting an untracked websocket should not raise."""
        manager = WebSocketManager()
        ws = _make_mock_websocket()

        # Should not raise
        manager.disconnect(ws)
        assert len(manager.active_connections) == 0

    @pytest.mark.asyncio
    async def test_disconnect_one_of_many(self):
        """Disconnecting one client should leave others intact."""
        manager = WebSocketManager()
        ws1 = _make_mock_websocket()
        ws2 = _make_mock_websocket()

        await manager.connect(ws1)
        await manager.connect(ws2)

        manager.disconnect(ws1)

        assert len(manager.active_connections) == 1
        assert ws1 not in manager.active_connections
        assert ws2 in manager.active_connections


# ===========================================================================
# Test: Broadcasting to multiple clients
# ===========================================================================


class TestBroadcasting:
    """WebSocketManager should broadcast JSON to all connected clients."""

    @pytest.mark.asyncio
    async def test_broadcast_json_to_all_clients(self):
        """broadcast_json() should send data to every connected client."""
        manager = WebSocketManager()
        ws1 = _make_mock_websocket()
        ws2 = _make_mock_websocket()

        await manager.connect(ws1)
        await manager.connect(ws2)

        data = {"type": "test", "message": "hello"}
        await manager.broadcast_json(data)

        ws1.send_json.assert_called_once_with(data)
        ws2.send_json.assert_called_once_with(data)

    @pytest.mark.asyncio
    async def test_broadcast_progress_sends_correct_format(self):
        """broadcast_progress() should send properly formatted progress data."""
        manager = WebSocketManager()
        ws = _make_mock_websocket()
        await manager.connect(ws)

        progress = _make_progress(task_id="task-042", discovered=20, total=20)
        await manager.broadcast_progress("task-042", progress)

        ws.send_json.assert_called_once()
        sent_data = ws.send_json.call_args[0][0]

        assert sent_data["type"] == "task_progress"
        assert sent_data["task_id"] == "task-042"
        assert sent_data["progress"]["task_id"] == "task-042"
        assert sent_data["progress"]["discovered"] == 20
        assert sent_data["progress"]["total"] == 20

    @pytest.mark.asyncio
    async def test_broadcast_progress_serializes_all_fields(self):
        """All TaskProgress fields should be present in the broadcast."""
        manager = WebSocketManager()
        ws = _make_mock_websocket()
        await manager.connect(ws)

        progress = _make_progress(
            task_id="task-100",
            discovered=10,
            downloading=2,
            completed=5,
            failed=1,
            total=10,
        )
        await manager.broadcast_progress("task-100", progress)

        sent_data = ws.send_json.call_args[0][0]
        p = sent_data["progress"]

        assert p["task_id"] == "task-100"
        assert p["discovered"] == 10
        assert p["downloading"] == 2
        assert p["completed"] == 5
        assert p["failed"] == 1
        assert p["total"] == 10


# ===========================================================================
# Test: Handling disconnected clients during broadcast
# ===========================================================================


class TestDisconnectedClientHandling:
    """Disconnected clients should be removed during broadcast without errors."""

    @pytest.mark.asyncio
    async def test_disconnected_client_removed_during_broadcast(self):
        """A client that fails during send should be removed from active connections."""
        manager = WebSocketManager()
        ws_good = _make_mock_websocket()
        ws_bad = _make_mock_websocket(fail_send=True)

        await manager.connect(ws_good)
        await manager.connect(ws_bad)
        assert len(manager.active_connections) == 2

        await manager.broadcast_json({"type": "test"})

        # Good client should have received the message
        ws_good.send_json.assert_called_once()
        # Bad client should have been removed
        assert ws_bad not in manager.active_connections
        assert len(manager.active_connections) == 1

    @pytest.mark.asyncio
    async def test_all_clients_disconnected_during_broadcast(self):
        """If all clients fail, all should be removed and no error raised."""
        manager = WebSocketManager()
        ws1 = _make_mock_websocket(fail_send=True)
        ws2 = _make_mock_websocket(fail_send=True)

        await manager.connect(ws1)
        await manager.connect(ws2)

        # Should not raise
        await manager.broadcast_json({"type": "test"})

        assert len(manager.active_connections) == 0

    @pytest.mark.asyncio
    async def test_broadcast_progress_handles_disconnected_clients(self):
        """broadcast_progress() should also handle disconnected clients gracefully."""
        manager = WebSocketManager()
        ws_good = _make_mock_websocket()
        ws_bad = _make_mock_websocket(fail_send=True)

        await manager.connect(ws_good)
        await manager.connect(ws_bad)

        progress = _make_progress()
        await manager.broadcast_progress("task-001", progress)

        # Good client received the message
        ws_good.send_json.assert_called_once()
        # Bad client removed
        assert ws_bad not in manager.active_connections
        assert len(manager.active_connections) == 1


# ===========================================================================
# Test: Empty connections (no error on broadcast)
# ===========================================================================


class TestEmptyConnections:
    """Broadcasting with no connections should not raise errors."""

    @pytest.mark.asyncio
    async def test_broadcast_json_no_connections(self):
        """broadcast_json() with no connections should complete without error."""
        manager = WebSocketManager()

        # Should not raise
        await manager.broadcast_json({"type": "test", "data": "hello"})

    @pytest.mark.asyncio
    async def test_broadcast_progress_no_connections(self):
        """broadcast_progress() with no connections should complete without error."""
        manager = WebSocketManager()
        progress = _make_progress()

        # Should not raise
        await manager.broadcast_progress("task-001", progress)

    @pytest.mark.asyncio
    async def test_active_connections_empty_initially(self):
        """A new WebSocketManager should have no active connections."""
        manager = WebSocketManager()
        assert len(manager.active_connections) == 0


# ===========================================================================
# Test: Progress data serialization
# ===========================================================================


class TestProgressSerialization:
    """TaskProgress should be correctly serialized to JSON for broadcasting."""

    @pytest.mark.asyncio
    async def test_progress_with_zero_values(self):
        """A progress with all zeros should serialize correctly."""
        manager = WebSocketManager()
        ws = _make_mock_websocket()
        await manager.connect(ws)

        progress = TaskProgress(task_id="task-empty")
        await manager.broadcast_progress("task-empty", progress)

        sent_data = ws.send_json.call_args[0][0]
        p = sent_data["progress"]
        assert p["discovered"] == 0
        assert p["downloading"] == 0
        assert p["completed"] == 0
        assert p["failed"] == 0
        assert p["total"] == 0

    @pytest.mark.asyncio
    async def test_progress_with_large_values(self):
        """Progress with large values should serialize correctly."""
        manager = WebSocketManager()
        ws = _make_mock_websocket()
        await manager.connect(ws)

        progress = TaskProgress(
            task_id="task-big",
            discovered=10000,
            downloading=500,
            completed=9000,
            failed=200,
            total=10000,
        )
        await manager.broadcast_progress("task-big", progress)

        sent_data = ws.send_json.call_args[0][0]
        p = sent_data["progress"]
        assert p["discovered"] == 10000
        assert p["completed"] == 9000
        assert p["total"] == 10000

    @pytest.mark.asyncio
    async def test_broadcast_json_arbitrary_data(self):
        """broadcast_json() should handle arbitrary JSON-serializable data."""
        manager = WebSocketManager()
        ws = _make_mock_websocket()
        await manager.connect(ws)

        data = {
            "type": "notification",
            "new_papers": 5,
            "downloaded": 3,
            "message": "New papers found!",
        }
        await manager.broadcast_json(data)

        ws.send_json.assert_called_once_with(data)
