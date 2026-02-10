/**
 * Papers page — browse, search, filter, and manage papers.
 *
 * Combines PaperFilters and PaperCard components with API integration
 * for listing papers, approving pending-review papers, and retrying
 * failed downloads.
 *
 * Requirements: 14.1, 14.2, 14.3, 14.4, 14.5, 4.5
 */

import { useCallback, useEffect, useState } from "react";
import { listPapers, approvePapers, retryDownload } from "../api/client";
import type { ListPapersParams, ScoredPaper } from "../types";
import { PaperCard } from "../components/PaperCard";
import { PaperFilters } from "../components/PaperFilters";

export function PapersPage() {
  const [papers, setPapers] = useState<ScoredPaper[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [params, setParams] = useState<ListPapersParams>({
    sort_by: "qscore",
    sort_order: "desc",
  });

  // Track selected DOIs for batch approval
  const [selectedDois, setSelectedDois] = useState<Set<string>>(new Set());
  const [approving, setApproving] = useState(false);

  const fetchPapers = useCallback(async (queryParams: ListPapersParams) => {
    setLoading(true);
    setError(null);
    try {
      const data = await listPapers(queryParams);
      setPapers(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载论文列表失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchPapers(params);
  }, [params, fetchPapers]);

  const handleParamsChange = (newParams: ListPapersParams) => {
    setParams(newParams);
  };

  const handleToggleSelect = (doi: string) => {
    setSelectedDois((prev) => {
      const next = new Set(prev);
      if (next.has(doi)) {
        next.delete(doi);
      } else {
        next.add(doi);
      }
      return next;
    });
  };

  const handleApprove = async () => {
    if (selectedDois.size === 0) return;
    setApproving(true);
    try {
      // Use a generic task ID — the backend will handle routing
      await approvePapers("current", Array.from(selectedDois));
      setSelectedDois(new Set());
      // Refresh the list
      await fetchPapers(params);
    } catch (err) {
      setError(err instanceof Error ? err.message : "审核操作失败");
    } finally {
      setApproving(false);
    }
  };

  const handleRetry = async (doi: string) => {
    try {
      await retryDownload(doi);
      // Refresh the list
      await fetchPapers(params);
    } catch (err) {
      setError(err instanceof Error ? err.message : "重试操作失败");
    }
  };

  return (
    <div className="space-y-6">
      <h2 className="text-2xl font-bold text-gray-900">论文浏览</h2>

      {/* Filters */}
      <PaperFilters params={params} onChange={handleParamsChange} />

      {/* Approve bar */}
      {selectedDois.size > 0 && (
        <div className="bg-blue-50 border border-blue-200 rounded-lg p-3 flex items-center justify-between">
          <span className="text-sm text-blue-700">
            已选择 {selectedDois.size} 篇论文
          </span>
          <button
            onClick={handleApprove}
            disabled={approving}
            className="px-4 py-1.5 bg-blue-600 text-white text-sm rounded hover:bg-blue-700 disabled:opacity-50"
            data-testid="approve-btn"
          >
            {approving ? "审核中..." : "确认下载"}
          </button>
        </div>
      )}

      {/* Error */}
      {error && (
        <p className="text-sm text-red-600" role="alert">
          {error}
        </p>
      )}

      {/* Loading */}
      {loading && (
        <p className="text-sm text-gray-500" data-testid="loading">
          加载中...
        </p>
      )}

      {/* Paper list */}
      {!loading && papers.length === 0 && (
        <div className="text-center text-gray-500 py-12" data-testid="empty-state">
          <p className="text-lg font-medium">暂无论文</p>
          <p className="text-sm mt-1">尝试调整搜索或筛选条件</p>
        </div>
      )}

      {!loading && papers.length > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4" data-testid="paper-list">
          {papers.map((paper) => (
            <PaperCard
              key={paper.metadata.doi}
              paper={paper}
              selected={selectedDois.has(paper.metadata.doi)}
              onToggleSelect={handleToggleSelect}
              onRetry={handleRetry}
            />
          ))}
        </div>
      )}
    </div>
  );
}
