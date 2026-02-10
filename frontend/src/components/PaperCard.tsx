/**
 * Compact paper card with Q-Score, status, actions, and AI analysis.
 */

import { useState } from "react";
import { PaperStatus, type ScoredPaper } from "../types";
import { getPaperPdfUrl, analyzePaper } from "../api/client";

function qBadgeCls(t: number) {
  if (t >= 60) return "bg-green-100 text-green-700";
  if (t >= 30) return "bg-yellow-100 text-yellow-700";
  return "bg-red-100 text-red-700";
}

const SL: Record<string, { label: string; cls: string }> = {
  [PaperStatus.AUTO_DOWNLOAD]:  { label: "自动下载", cls: "text-green-700 bg-green-50" },
  [PaperStatus.PENDING_REVIEW]: { label: "待审核",   cls: "text-yellow-700 bg-yellow-50" },
  [PaperStatus.FOLDED]:         { label: "折叠",     cls: "text-gray-500 bg-gray-50" },
  [PaperStatus.DOWNLOADING]:    { label: "下载中",   cls: "text-blue-700 bg-blue-50" },
  [PaperStatus.DOWNLOADED]:     { label: "已下载",   cls: "text-green-700 bg-green-50" },
  [PaperStatus.PAYWALL_LOCKED]: { label: "付费墙",   cls: "text-orange-700 bg-orange-50" },
  [PaperStatus.FAILED]:         { label: "失败",     cls: "text-red-700 bg-red-50" },
};

export interface PaperCardProps {
  paper: ScoredPaper;
  selected?: boolean;
  onToggleSelect?: (doi: string) => void;
  onRetry?: (doi: string) => void;
}

export function PaperCard({ paper, selected, onToggleSelect, onRetry }: PaperCardProps) {
  const { metadata: m, qscore: q, status, summary, topic_tag, relevance_reason } = paper;
  const s = SL[status] ?? SL[PaperStatus.FOLDED];
  const score = Math.round(q.total);

  const [analyzing, setAnalyzing] = useState(false);
  const [analysis, setAnalysis] = useState<string | null>(null);
  const [showAnalysis, setShowAnalysis] = useState(false);

  const handleAnalyze = async () => {
    if (analysis) {
      setShowAnalysis(!showAnalysis);
      return;
    }
    setAnalyzing(true);
    setShowAnalysis(true);
    try {
      const result = await analyzePaper(m.doi);
      setAnalysis(result.analysis);
    } catch (err) {
      setAnalysis(err instanceof Error ? `分析失败: ${err.message}` : "分析失败");
    } finally {
      setAnalyzing(false);
    }
  };

  const isDownloaded = status === PaperStatus.DOWNLOADED || status === PaperStatus.AUTO_DOWNLOAD;

  return (
    <div className="bg-white rounded-lg border border-gray-100 p-3 hover:shadow-sm transition-shadow space-y-2">
      {/* Title row */}
      <div className="flex items-start gap-2">
        <span
          className={`shrink-0 px-1.5 py-0.5 rounded text-[10px] font-bold ${qBadgeCls(q.total)}`}
          data-testid="qscore-badge"
        >
          Q: {score}
        </span>
        <div className="flex-1 min-w-0">
          <h4 className="text-xs font-medium text-gray-900 leading-snug line-clamp-2">{m.title}</h4>
          <p className="text-[10px] text-gray-400 mt-0.5 truncate">
            {m.authors.slice(0, 3).join(", ")}{m.authors.length > 3 ? " ..." : ""} · {m.venue} {m.year}
            {m.citation_count != null && ` · ${m.citation_count} 引用`}
          </p>
        </div>
      </div>

      {/* Summary + tags + reason */}
      {(summary || topic_tag || relevance_reason) && (
        <div className="flex items-center gap-1.5 flex-wrap">
          {topic_tag && (
            <span className="text-[10px] px-1.5 py-0.5 rounded bg-purple-50 text-purple-600">{topic_tag}</span>
          )}
          {summary && <span className="text-[10px] text-gray-500">{summary}</span>}
          {relevance_reason && <span className="text-[10px] text-gray-400 italic">{relevance_reason}</span>}
        </div>
      )}

      {/* Status + actions */}
      <div className="flex items-center gap-2">
        <span className={`text-[10px] px-1.5 py-0.5 rounded font-medium ${s.cls}`} data-testid="status-badge">
          {s.label}
        </span>

        <div className="flex-1" />

        {status === PaperStatus.PENDING_REVIEW && onToggleSelect && (
          <label className="flex items-center gap-1 text-[10px] text-gray-600 cursor-pointer">
            <input
              type="checkbox"
              checked={selected}
              onChange={() => onToggleSelect(m.doi)}
              className="rounded"
              data-testid="approve-checkbox"
            />
            批准
          </label>
        )}

        {status === PaperStatus.FAILED && onRetry && (
          <button
            onClick={() => onRetry(m.doi)}
            className="text-[10px] text-red-600 hover:text-red-800"
            data-testid="retry-btn"
          >
            🔄 重试
          </button>
        )}

        {isDownloaded && (
          <>
            <button
              onClick={handleAnalyze}
              disabled={analyzing}
              className={`text-[10px] px-1.5 py-0.5 rounded transition-colors ${
                analyzing
                  ? "bg-purple-100 text-purple-400"
                  : analysis
                    ? "bg-purple-50 text-purple-600 hover:bg-purple-100"
                    : "bg-purple-50 text-purple-600 hover:bg-purple-100"
              }`}
            >
              {analyzing ? (
                <span className="flex items-center gap-1">
                  <span className="w-2.5 h-2.5 border border-purple-300 border-t-purple-600 rounded-full animate-spin" />
                  分析中
                </span>
              ) : analysis ? (
                showAnalysis ? "收起分析" : "🤖 查看分析"
              ) : (
                "🤖 AI 分析"
              )}
            </button>
            <a href={getPaperPdfUrl(m.doi)} target="_blank" rel="noopener noreferrer"
              className="text-[10px] text-blue-600 hover:text-blue-800"
              data-testid="pdf-preview-btn">
              📄 PDF
            </a>
          </>
        )}
      </div>

      {/* Analysis panel */}
      {showAnalysis && (
        <div className="bg-purple-50/50 rounded-lg p-2.5 text-[11px] text-gray-700 leading-relaxed border border-purple-100">
          {analyzing ? (
            <div className="flex items-center gap-2 text-purple-500 py-2">
              <span className="w-3.5 h-3.5 border-2 border-purple-200 border-t-purple-600 rounded-full animate-spin" />
              正在读取论文并分析与你研究方向的关联...
            </div>
          ) : (
            <div className="whitespace-pre-wrap">{analysis}</div>
          )}
        </div>
      )}
    </div>
  );
}
