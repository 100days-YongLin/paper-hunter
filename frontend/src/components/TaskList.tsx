/**
 * Task list component.
 *
 * Fetches and displays all tasks with their status, venue/ISSN, keywords,
 * and creation time. Status is shown as a colored badge.
 *
 * Requirements: 13.1, 13.4
 */

import { useEffect, useState } from "react";
import { listTasks } from "../api/client";
import type { FetchTask } from "../types";

/** Status badge color mapping. */
const STATUS_STYLES: Record<string, string> = {
  pending: "bg-gray-100 text-gray-700",
  running: "bg-blue-100 text-blue-700",
  completed: "bg-green-100 text-green-700",
  failed: "bg-red-100 text-red-700",
};

/** Status display labels. */
const STATUS_LABELS: Record<string, string> = {
  pending: "等待中",
  running: "运行中",
  completed: "已完成",
  failed: "失败",
};

export interface TaskListProps {
  /** Increment this value to trigger a refresh. */
  refreshTrigger?: number;
}

export function TaskList({ refreshTrigger }: TaskListProps) {
  const [tasks, setTasks] = useState<FetchTask[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;

    async function fetchTasks() {
      setLoading(true);
      setError(null);
      try {
        const data = await listTasks();
        if (!cancelled) {
          setTasks(data);
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "加载任务列表失败");
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }

    fetchTasks();

    return () => {
      cancelled = true;
    };
  }, [refreshTrigger]);

  /** Truncate a task ID for display. */
  const truncateId = (id: string) =>
    id.length > 8 ? `${id.slice(0, 8)}...` : id;

  /** Format ISO datetime to a readable string. */
  const formatTime = (iso: string) => {
    try {
      return new Date(iso).toLocaleString("zh-CN");
    } catch {
      return iso;
    }
  };

  if (loading) {
    return (
      <div className="bg-white rounded-lg shadow p-6">
        <h3 className="text-lg font-semibold text-gray-900 mb-4">任务列表</h3>
        <p className="text-sm text-gray-500">加载中...</p>
      </div>
    );
  }

  if (error) {
    return (
      <div className="bg-white rounded-lg shadow p-6">
        <h3 className="text-lg font-semibold text-gray-900 mb-4">任务列表</h3>
        <p className="text-sm text-red-600" role="alert">{error}</p>
      </div>
    );
  }

  return (
    <div className="bg-white rounded-lg shadow p-6">
      <h3 className="text-lg font-semibold text-gray-900 mb-4">任务列表</h3>

      {tasks.length === 0 ? (
        <p className="text-sm text-gray-500">暂无任务</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b text-left text-gray-500">
                <th className="pb-2 pr-4">ID</th>
                <th className="pb-2 pr-4">来源</th>
                <th className="pb-2 pr-4">关键词</th>
                <th className="pb-2 pr-4">状态</th>
                <th className="pb-2">创建时间</th>
              </tr>
            </thead>
            <tbody>
              {tasks.map((task) => (
                <tr key={task.id} className="border-b last:border-b-0">
                  <td className="py-3 pr-4 font-mono text-xs text-gray-600" title={task.id}>
                    {truncateId(task.id)}
                  </td>
                  <td className="py-3 pr-4 text-gray-700">
                    {task.venue_key || task.issn || "—"}
                  </td>
                  <td className="py-3 pr-4 text-gray-700">
                    {task.keywords.length > 0
                      ? task.keywords.join(", ")
                      : "—"}
                  </td>
                  <td className="py-3 pr-4">
                    <span
                      className={`inline-block px-2 py-0.5 rounded-full text-xs font-medium ${
                        STATUS_STYLES[task.status] ?? "bg-gray-100 text-gray-700"
                      }`}
                    >
                      {STATUS_LABELS[task.status] ?? task.status}
                    </span>
                  </td>
                  <td className="py-3 text-gray-500 text-xs">
                    {formatTime(task.created_at)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
