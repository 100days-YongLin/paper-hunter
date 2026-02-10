/**
 * Real-time task progress component.
 *
 * Uses the WebSocket hook to display live progress counters and bars
 * for: discovered, downloading, completed, failed, and total papers.
 *
 * Requirements: 13.3, 13.4
 */

import { useWebSocket } from "../hooks/useWebSocket";
import type { TaskProgress as TaskProgressData } from "../types";

/** Single progress bar row. */
function ProgressBar({
  label,
  value,
  total,
  color,
}: {
  label: string;
  value: number;
  total: number;
  color: string;
}) {
  const percentage = total > 0 ? Math.round((value / total) * 100) : 0;

  return (
    <div className="space-y-1">
      <div className="flex justify-between text-sm">
        <span className="text-gray-600">{label}</span>
        <span className="text-gray-900 font-medium">
          {value} / {total} ({percentage}%)
        </span>
      </div>
      <div className="w-full bg-gray-200 rounded-full h-2">
        <div
          className={`h-2 rounded-full transition-all duration-300 ${color}`}
          style={{ width: `${percentage}%` }}
          role="progressbar"
          aria-valuenow={value}
          aria-valuemin={0}
          aria-valuemax={total}
        />
      </div>
    </div>
  );
}

/** Connection status indicator. */
function StatusDot({ status }: { status: string }) {
  const colors: Record<string, string> = {
    connected: "bg-green-500",
    connecting: "bg-yellow-500",
    disconnected: "bg-red-500",
  };

  const labels: Record<string, string> = {
    connected: "已连接",
    connecting: "连接中...",
    disconnected: "未连接",
  };

  return (
    <span className="flex items-center gap-1.5 text-xs text-gray-500">
      <span className={`inline-block w-2 h-2 rounded-full ${colors[status] ?? "bg-gray-400"}`} />
      {labels[status] ?? status}
    </span>
  );
}

export interface TaskProgressProps {
  /** Optional external progress data (overrides WebSocket data when provided). */
  progress?: TaskProgressData | null;
}

export function TaskProgress({ progress: externalProgress }: TaskProgressProps = {}) {
  const { progress: wsProgress, status } = useWebSocket();

  const progress = externalProgress ?? wsProgress;

  return (
    <div className="bg-white rounded-lg shadow p-6 space-y-4">
      <div className="flex items-center justify-between">
        <h3 className="text-lg font-semibold text-gray-900">实时进度</h3>
        <StatusDot status={status} />
      </div>

      {progress ? (
        <div className="space-y-3">
          <div className="text-sm text-gray-500">
            任务 ID: <span className="font-mono text-gray-700">{progress.task_id}</span>
          </div>

          <ProgressBar
            label="已发现"
            value={progress.discovered}
            total={progress.total}
            color="bg-blue-500"
          />
          <ProgressBar
            label="下载中"
            value={progress.downloading}
            total={progress.total}
            color="bg-yellow-500"
          />
          <ProgressBar
            label="已完成"
            value={progress.completed}
            total={progress.total}
            color="bg-green-500"
          />
          <ProgressBar
            label="失败"
            value={progress.failed}
            total={progress.total}
            color="bg-red-500"
          />

          {/* Summary stats */}
          <div className="flex gap-4 pt-2 border-t text-sm">
            <div className="text-center flex-1">
              <div className="text-2xl font-bold text-blue-600">{progress.discovered}</div>
              <div className="text-gray-500">已发现</div>
            </div>
            <div className="text-center flex-1">
              <div className="text-2xl font-bold text-yellow-600">{progress.downloading}</div>
              <div className="text-gray-500">下载中</div>
            </div>
            <div className="text-center flex-1">
              <div className="text-2xl font-bold text-green-600">{progress.completed}</div>
              <div className="text-gray-500">已完成</div>
            </div>
            <div className="text-center flex-1">
              <div className="text-2xl font-bold text-red-600">{progress.failed}</div>
              <div className="text-gray-500">失败</div>
            </div>
          </div>
        </div>
      ) : (
        <p className="text-sm text-gray-500">等待任务进度数据...</p>
      )}
    </div>
  );
}
