/**
 * Compact real-time task progress display.
 */

import { useWebSocket } from "../hooks/useWebSocket";
import type { TaskProgress as TP } from "../types";

const STAGES: Record<string, { icon: string; color: string }> = {
  fetching:    { icon: "🔍", color: "text-blue-600" },
  enriching:   { icon: "📚", color: "text-indigo-600" },
  filtering:   { icon: "🔬", color: "text-purple-600" },
  ranking:     { icon: "📊", color: "text-orange-600" },
  downloading: { icon: "⬇️", color: "text-green-600" },
  done:        { icon: "✅", color: "text-green-700" },
  error:       { icon: "❌", color: "text-red-600" },
  no_results:  { icon: "📭", color: "text-yellow-600" },
};

const ACTIVE = new Set(["fetching", "enriching", "filtering", "ranking", "downloading", "running"]);

export interface TaskProgressProps {
  progress?: TP | null;
}

export function TaskProgress({ progress: ext }: TaskProgressProps = {}) {
  const { progress: ws, status } = useWebSocket();
  const p = ext ?? ws;
  const stage = STAGES[p?.status ?? ""] ?? { icon: "⏳", color: "text-blue-600" };
  const isActive = ACTIVE.has(p?.status ?? "");

  const dlTotal = p?.total ?? 0;
  const dlDone = (p?.completed ?? 0) + (p?.failed ?? 0);
  const dlPct = dlTotal > 0 ? Math.round((dlDone / dlTotal) * 100) : 0;

  return (
    <div className="bg-white rounded-lg shadow p-4 space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold text-gray-800">实时进度</h3>
        <span className="flex items-center gap-1 text-[10px] text-gray-400">
          <span className={`w-1.5 h-1.5 rounded-full ${
            status === "connected" ? "bg-green-500" : status === "connecting" ? "bg-yellow-500" : "bg-red-400"
          }`} />
          {status === "connected" ? "已连接" : status === "connecting" ? "连接中" : "未连接"}
        </span>
      </div>

      {p ? (
        <div className="space-y-2">
          {/* Stage + message */}
          <div className="flex items-center gap-2">
            <span className="text-base">{stage.icon}</span>
            <span className={`text-xs font-medium ${stage.color}`}>{p.message || p.status}</span>
            {isActive && (
              <span className="w-3.5 h-3.5 border-2 border-blue-200 border-t-blue-600 rounded-full animate-spin" />
            )}
          </div>

          {/* Stats row */}
          <div className="flex gap-3 text-xs">
            <Stat label="发现" value={p.discovered} color="text-blue-600" />
            <Stat label="下载中" value={p.downloading} color="text-yellow-600" />
            <Stat label="完成" value={p.completed} color="text-green-600" />
            {p.failed > 0 && <Stat label="失败" value={p.failed} color="text-red-600" />}
          </div>

          {/* Progress bar */}
          {dlTotal > 0 && (
            <div className="space-y-0.5">
              <div className="flex justify-between text-[10px] text-gray-500">
                <span>下载进度</span>
                <span>{dlDone}/{dlTotal} ({dlPct}%)</span>
              </div>
              <div className="w-full bg-gray-100 rounded-full h-1.5">
                <div className="h-1.5 rounded-full bg-green-500 transition-all" style={{ width: `${dlPct}%` }}
                  role="progressbar" aria-valuenow={dlDone} aria-valuemin={0} aria-valuemax={dlTotal} />
              </div>
            </div>
          )}
        </div>
      ) : (
        <p className="text-xs text-gray-400 py-2">等待任务启动...</p>
      )}
    </div>
  );
}

function Stat({ label, value, color }: { label: string; value: number; color: string }) {
  return (
    <div className="flex items-baseline gap-1">
      <span className={`text-lg font-bold ${color}`}>{value}</span>
      <span className="text-gray-400">{label}</span>
    </div>
  );
}
