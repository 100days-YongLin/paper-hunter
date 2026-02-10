/**
 * Compact task history list with status badges.
 */

import { useEffect, useState } from "react";
import { listTasks } from "../api/client";
import type { FetchTask } from "../types";

const STATUS: Record<string, { label: string; cls: string }> = {
  pending:    { label: "等待中", cls: "bg-gray-100 text-gray-600" },
  running:    { label: "运行中", cls: "bg-blue-100 text-blue-700" },
  completed:  { label: "完成",   cls: "bg-green-100 text-green-700" },
  failed:     { label: "失败",   cls: "bg-red-100 text-red-700" },
  no_results: { label: "无结果", cls: "bg-yellow-100 text-yellow-700" },
};

export interface TaskListProps {
  refreshTrigger?: number;
}

export function TaskList({ refreshTrigger }: TaskListProps) {
  const [tasks, setTasks] = useState<FetchTask[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const data = await listTasks();
        if (!cancelled) setTasks(data);
      } catch { /* ignore */ }
      if (!cancelled) setLoading(false);
    })();
    return () => { cancelled = true; };
  }, [refreshTrigger]);

  // Auto-refresh while any task is running
  useEffect(() => {
    const hasRunning = tasks.some((t) => t.status === "running" || t.status === "pending");
    if (!hasRunning) return;
    const timer = setInterval(async () => {
      try {
        const data = await listTasks();
        setTasks(data);
      } catch { /* ignore */ }
    }, 5000);
    return () => clearInterval(timer);
  }, [tasks]);

  if (loading) return null;
  if (!tasks.length) return null;

  // Group tasks by venue prefix (e.g. "conf/chi" groups chi2024, chi2025)
  // Show newest first
  const sorted = [...tasks].reverse();

  return (
    <div className="bg-white rounded-lg shadow p-4">
      <div className="flex items-center justify-between mb-3">
        <h3 className="text-sm font-semibold text-gray-800">任务历史</h3>
        <span className="text-xs text-gray-400">{tasks.length} 个任务</span>
      </div>
      <div className="space-y-1.5 max-h-80 overflow-y-auto">
        {sorted.map((t) => {
          const s = STATUS[t.status] ?? STATUS.pending;
          const source = t.venue_key || t.issn || "—";
          const time = (() => {
            try { return new Date(t.created_at).toLocaleString("zh-CN", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" }); }
            catch { return ""; }
          })();
          return (
            <div key={t.id} className="flex items-center gap-2 px-2 py-1.5 rounded hover:bg-gray-50 text-xs">
              <span className={`shrink-0 px-1.5 py-0.5 rounded text-[10px] font-medium ${s.cls}`}>
                {s.label}
              </span>
              <span className="text-gray-700 font-mono truncate flex-1" title={source}>
                {source}
              </span>
              {t.keywords.length > 0 && (
                <span className="text-gray-400 truncate max-w-[120px]" title={t.keywords.join(", ")}>
                  {t.keywords.join(", ")}
                </span>
              )}
              <span className="text-gray-400 shrink-0">{time}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}
