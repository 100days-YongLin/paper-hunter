/**
 * Custom React hook for WebSocket connection to the progress endpoint.
 *
 * Connects to `/ws/progress`, handles automatic reconnection on disconnect,
 * and exposes the latest `TaskProgress` data.
 *
 * Requirements: 13.3
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { WS_BASE_URL } from "../api/client";
import type { TaskProgress } from "../types";

/** Connection state exposed to consumers. */
export type WebSocketStatus = "connecting" | "connected" | "disconnected";

export interface UseWebSocketResult {
  /** Latest progress message received (null until first message). */
  progress: TaskProgress | null;
  /** Current connection status. */
  status: WebSocketStatus;
  /** Manually trigger a reconnect. */
  reconnect: () => void;
}

/** Default reconnect delay in milliseconds. */
const RECONNECT_DELAY_MS = 3000;

/**
 * Hook that maintains a WebSocket connection to the backend progress endpoint.
 *
 * @param autoConnect - Whether to connect automatically on mount (default `true`).
 */
export function useWebSocket(autoConnect = true): UseWebSocketResult {
  const [progress, setProgress] = useState<TaskProgress | null>(null);
  const [status, setStatus] = useState<WebSocketStatus>("disconnected");

  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const mountedRef = useRef(true);

  const connect = useCallback(() => {
    // Clean up any existing connection
    if (wsRef.current) {
      wsRef.current.close();
      wsRef.current = null;
    }

    if (!mountedRef.current) return;

    setStatus("connecting");

    const ws = new WebSocket(`${WS_BASE_URL}/ws/progress`);
    wsRef.current = ws;

    ws.onopen = () => {
      if (mountedRef.current) {
        setStatus("connected");
      }
    };

    ws.onmessage = (event) => {
      if (!mountedRef.current) return;
      try {
        const data = JSON.parse(event.data) as TaskProgress;
        setProgress(data);
      } catch {
        // Ignore malformed messages
      }
    };

    ws.onclose = () => {
      if (!mountedRef.current) return;
      setStatus("disconnected");
      wsRef.current = null;

      // Schedule reconnect
      reconnectTimerRef.current = setTimeout(() => {
        if (mountedRef.current) {
          connect();
        }
      }, RECONNECT_DELAY_MS);
    };

    ws.onerror = () => {
      // The `onclose` handler will fire after `onerror`, so reconnect
      // logic is handled there.
    };
  }, []);

  useEffect(() => {
    mountedRef.current = true;

    if (autoConnect) {
      connect();
    }

    return () => {
      mountedRef.current = false;
      if (reconnectTimerRef.current) {
        clearTimeout(reconnectTimerRef.current);
      }
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
    };
  }, [autoConnect, connect]);

  return { progress, status, reconnect: connect };
}
