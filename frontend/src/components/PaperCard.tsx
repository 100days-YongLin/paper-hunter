/**
 * Paper card component — displays a single paper with its metadata,
 * Q-Score, status, and action buttons.
 *
 * Requirements: 14.1, 14.4, 4.5
 */

import { PaperStatus, type ScoredPaper } from "../types";
import { getPaperPdfUrl } from "../api/client";

/** Q-Score color coding: green ≥60, yellow 30-59, red <30 */
function qscoreColor(total: number): string {
  if (total >= 60) return "bg-green-100 text-green-800";
  if (total >= 30) return "bg-yellow-100 text-yellow-800";
  return "bg-red-100 text-red-800";
}

/** Status badge styles and labels */
const STATUS_STYLES: Record<string, string> = {
  [PaperStatus.AUTO_DOWNLOAD]: "bg-green-100 text-green-700",
  [PaperStatus.PENDING_REVIEW]: "bg-yellow-100 text-yellow-700",
  [PaperStatus.FOLDED]: "bg-gray-100 text-gray-700",
  [PaperStatus.DOWNLOADING]: "bg-blue-100 text-blue-700",
  [PaperStatus.DOWNLOADED]: "bg-green-100 text-green-700",
  [PaperStatus.PAYWALL_LOCKED]: "bg-orange-100 text-orange-700",
  [PaperStatus.FAILED]: "bg-red-100 text-red-700",
};

const STATUS_LABELS: Record<string, string> = {
  [PaperStatus.AUTO_DOWNLOAD]: "自动下载",
  [PaperStatus.PENDING_REVIEW]: "待审核",
  [PaperStatus.FOLDED]: "折叠",
  [PaperStatus.DOWNLOADING]: "下载中",
  [PaperStatus.DOWNLOADED]: "已下载",
  [PaperStatus.PAYWALL_LOCKED]: "付费墙",
  [PaperStatus.FAILED]: "失败",
};

export interface PaperCardProps {
  paper: ScoredPaper;
  /** Whether this paper is selected for approval */
  selected?: boolean;
  /** Called when the approval checkbox is toggled */
  onToggleSelect?: (doi: string) => void;
  /** Called when the retry button is clicked */
  onRetry?: (doi: string) => void;
}

export function PaperCard({
  paper,
  selected = false,
  onToggleSelect,
  onRetry,
}: PaperCardProps) {
  const { metadata, qscore, status, relevance_reason, summary, topic_tag } =
    paper;

  const pdfUrl = getPaperPdfUrl(metadata.doi);

  return (
    <div className="bg-white rounded-lg shadow p-4 space-y-3" data-testid="paper-card">
      {/* Header: title + Q-Score */}
      <div className="flex items-start justify-between gap-3">
        <h3 className="text-sm font-semibold text-gray-900 flex-1">
          {metadata.title}
        </h3>
        <span
          className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-bold ${qscoreColor(qscore.total)}`}
          data-testid="qscore-badge"
        >
          Q: {Math.round(qscore.total)}
        </span>
      </div>

      {/* Authors, venue, year */}
      <div className="text-xs text-gray-500 space-y-1">
        <p>
          <span className="font-medium">作者:</span>{" "}
          {metadata.authors.join(", ")}
        </p>
        <p>
          <span className="font-medium">会议/期刊:</span> {metadata.venue}{" "}
          <span className="font-medium">年份:</span> {metadata.year}
        </p>
      </div>

      {/* Status badge + topic tag */}
      <div className="flex items-center gap-2 flex-wrap">
        <span
          className={`inline-block px-2 py-0.5 rounded-full text-xs font-medium ${
            STATUS_STYLES[status] ?? "bg-gray-100 text-gray-700"
          }`}
          data-testid="status-badge"
        >
          {STATUS_LABELS[status] ?? status}
        </span>
        {topic_tag && (
          <span className="inline-block px-2 py-0.5 rounded-full text-xs font-medium bg-purple-100 text-purple-700">
            {topic_tag}
          </span>
        )}
      </div>

      {/* Summary */}
      {summary && (
        <p className="text-xs text-gray-600">
          <span className="font-medium">摘要:</span> {summary}
        </p>
      )}

      {/* Relevance reason */}
      {relevance_reason && (
        <p className="text-xs text-gray-500 italic">
          <span className="font-medium">相关性:</span> {relevance_reason}
        </p>
      )}

      {/* Actions */}
      <div className="flex items-center gap-3 pt-1">
        {/* PDF preview button */}
        <a
          href={pdfUrl}
          target="_blank"
          rel="noopener noreferrer"
          className="text-xs text-blue-600 hover:text-blue-800 underline"
          data-testid="pdf-preview-btn"
        >
          📄 预览 PDF
        </a>

        {/* Approve checkbox for PENDING_REVIEW papers */}
        {status === PaperStatus.PENDING_REVIEW && onToggleSelect && (
          <label className="flex items-center gap-1 text-xs text-gray-700 cursor-pointer">
            <input
              type="checkbox"
              checked={selected}
              onChange={() => onToggleSelect(metadata.doi)}
              data-testid="approve-checkbox"
            />
            确认下载
          </label>
        )}

        {/* Retry button for FAILED papers */}
        {status === PaperStatus.FAILED && onRetry && (
          <button
            onClick={() => onRetry(metadata.doi)}
            className="text-xs text-red-600 hover:text-red-800 underline"
            data-testid="retry-btn"
          >
            🔄 重试下载
          </button>
        )}
      </div>
    </div>
  );
}
