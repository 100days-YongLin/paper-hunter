/**
 * Failed papers list component.
 *
 * Fetches and displays papers with FAILED or PAYWALL_LOCKED status.
 * Provides a retry button for each failed paper.
 *
 * Requirements: 15.4, 15.5
 */

import { useEffect, useState } from "react";
import { listPapers, retryDownload } from "../api/client";
import type { ScoredPaper } from "../types";
import { PaperStatus } from "../types";

/** Status display labels. */
const STATUS_LABELS: Record<string, string> = {
  [PaperStatus.FAILED]: "下载失败",
  [PaperStatus.PAYWALL_LOCKED]: "付费墙锁定",
};

/** Status badge styles. */
const STATUS_STYLES: Record<string, string> = {
  [PaperStatus.FAILED]: "bg-red-100 text-red-700",
  [PaperStatus.PAYWALL_LOCKED]: "bg-orange-100 text-orange-700",
};

export interface FailedPapersListProps {
  /** Increment to trigger a refresh. */
  refreshTrigger?: number;
}

export function FailedPapersList({ refreshTrigger }: FailedPapersListProps) {
  const [papers, setPapers] = useState<ScoredPaper[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [retryingDoi, setRetryingDoi] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;

    async function fetchFailedPapers() {
      setLoading(true);
      setError(null);
      try {
        // Fetch all papers and filter client-side for failed/paywall_locked status
        const allPapers = await listPapers({ sort_by: "qscore", sort_order: "desc" });
        const filtered = allPapers.filter(
          (p) =>
            p.status === PaperStatus.FAILED ||
            p.status === PaperStatus.PAYWALL_LOCKED
        );

        if (!cancelled) {
          setPapers(filtered);
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "加载失败论文列表失败");
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }

    fetchFailedPapers();

    return () => {
      cancelled = true;
    };
  }, [refreshTrigger]);

  const handleRetry = async (doi: string) => {
    setRetryingDoi(doi);
    try {
      await retryDownload(doi);
      // Remove the paper from the list after successful retry initiation
      setPapers((prev) => prev.filter((p) => p.metadata.doi !== doi));
    } catch (err) {
      setError(err instanceof Error ? err.message : "重试操作失败");
    } finally {
      setRetryingDoi(null);
    }
  };

  if (loading) {
    return (
      <div className="bg-white rounded-lg shadow p-6">
        <h3 className="text-lg font-semibold text-gray-900 mb-4">失败论文</h3>
        <p className="text-sm text-gray-500" data-testid="loading">加载中...</p>
      </div>
    );
  }

  if (error) {
    return (
      <div className="bg-white rounded-lg shadow p-6">
        <h3 className="text-lg font-semibold text-gray-900 mb-4">失败论文</h3>
        <p className="text-sm text-red-600" role="alert">{error}</p>
      </div>
    );
  }

  return (
    <div className="bg-white rounded-lg shadow p-6">
      <h3 className="text-lg font-semibold text-gray-900 mb-4">失败论文</h3>

      {papers.length === 0 ? (
        <p className="text-sm text-gray-500" data-testid="empty-state">暂无失败论文</p>
      ) : (
        <div className="space-y-3" data-testid="failed-papers-list">
          {papers.map((paper) => (
            <div
              key={paper.metadata.doi}
              className="border border-gray-200 rounded-lg p-4 flex items-start justify-between gap-4"
              data-testid={`failed-paper-${paper.metadata.doi}`}
            >
              <div className="flex-1 min-w-0">
                <p className="text-sm font-medium text-gray-900 truncate" title={paper.metadata.title}>
                  {paper.metadata.title}
                </p>
                <p className="text-xs text-gray-500 mt-1 font-mono" data-testid="paper-doi">
                  DOI: {paper.metadata.doi}
                </p>
                <div className="flex items-center gap-2 mt-2">
                  <span
                    className={`inline-block px-2 py-0.5 rounded-full text-xs font-medium ${
                      STATUS_STYLES[paper.status] ?? "bg-gray-100 text-gray-700"
                    }`}
                    data-testid="status-badge"
                  >
                    {STATUS_LABELS[paper.status] ?? paper.status}
                  </span>
                  {paper.relevance_reason && (
                    <span className="text-xs text-gray-500" data-testid="failure-reason">
                      {paper.relevance_reason}
                    </span>
                  )}
                </div>
              </div>
              <button
                onClick={() => handleRetry(paper.metadata.doi)}
                disabled={retryingDoi === paper.metadata.doi}
                className="px-3 py-1.5 bg-blue-600 text-white text-xs rounded hover:bg-blue-700 disabled:opacity-50 whitespace-nowrap"
                data-testid={`retry-btn-${paper.metadata.doi}`}
              >
                {retryingDoi === paper.metadata.doi ? "重试中..." : "重试下载"}
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
