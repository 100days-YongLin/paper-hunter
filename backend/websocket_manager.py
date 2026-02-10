"""WebSocket connection manager for AutoPaper Hunter.

Manages WebSocket connections and broadcasts real-time task progress updates
to all connected Dashboard clients.

Requirements: 8.3 (push notifications for new papers), 13.3 (real-time task progress)
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Set

from fastapi import WebSocket

from backend.models import TaskProgress

logger = logging.getLogger(__name__)


class WebSocketManager:
    """Manage WebSocket connections and broadcast messages.

    Tracks active WebSocket connections and provides methods to broadcast
    JSON data (including task progress) to all connected clients.

    Disconnected clients are automatically removed during broadcast.

    Error handling strategy (from design doc):
    - Connection disconnect: client is removed from active connections.
    - Broadcast failure: logged as warning, does NOT interrupt backend pipeline.
    """

    def __init__(self) -> None:
        self._active_connections: List[WebSocket] = []
        self._latest_progress: Dict[str, Dict[str, Any]] = {}  # task_id -> last progress data

    @property
    def active_connections(self) -> List[WebSocket]:
        """Return a copy of the active connections list."""
        return list(self._active_connections)

    async def connect(self, websocket: WebSocket) -> None:
        """Accept and track a new WebSocket connection.

        Sends any cached progress data immediately upon connection.
        """
        await websocket.accept()
        self._active_connections.append(websocket)
        logger.info(
            "WebSocket client connected. Total connections: %d",
            len(self._active_connections),
        )

        # Send cached progress for all active tasks
        for task_id, data in self._latest_progress.items():
            try:
                await websocket.send_json(data)
            except Exception as exc:
                logger.warning("Failed to send cached progress to new client: %s", exc)

    def disconnect(self, websocket: WebSocket) -> None:
        """Remove a disconnected WebSocket from the active connections.

        Parameters
        ----------
        websocket:
            The WebSocket connection to remove.
        """
        if websocket in self._active_connections:
            self._active_connections.remove(websocket)
            logger.info(
                "WebSocket client disconnected. Total connections: %d",
                len(self._active_connections),
            )
        else:
            logger.warning("Attempted to disconnect an untracked WebSocket.")

    async def broadcast_progress(self, task_id: str, progress: TaskProgress) -> None:
        """Broadcast task progress update to all connected clients.

        Also caches the latest progress so new clients get it immediately.
        """
        data: Dict[str, Any] = {
            "type": "task_progress",
            "task_id": task_id,
            "progress": progress.model_dump(),
        }
        self._latest_progress[task_id] = data
        await self.broadcast_json(data)

    async def broadcast_json(self, data: Dict[str, Any]) -> None:
        """Broadcast a JSON-serializable dict to all connected clients.

        Disconnected or errored clients are removed from the active
        connections list. Broadcast failures are logged but do NOT raise
        exceptions, ensuring the backend pipeline is never interrupted.

        Parameters
        ----------
        data:
            A JSON-serializable dictionary to send to all clients.
        """
        disconnected: List[WebSocket] = []

        for connection in self._active_connections:
            try:
                await connection.send_json(data)
            except Exception as exc:
                logger.warning(
                    "Failed to send to WebSocket client, removing: %s", exc
                )
                disconnected.append(connection)

        # Remove disconnected clients
        for connection in disconnected:
            if connection in self._active_connections:
                self._active_connections.remove(connection)

        if disconnected:
            logger.info(
                "Removed %d disconnected client(s). Active connections: %d",
                len(disconnected),
                len(self._active_connections),
            )
