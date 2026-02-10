/**
 * Papers page — browse, filter, batch retry failed downloads.
 */

import { useCallback, useEffect, useState } from "react";
import { listPapers, retryDownload, batchRetryDownloads } from "../api/client";
import type { ListPapersParams, ScoredPaper } from "../types";
import { PaperStatus } from "../types";
import { PaperCard } from "../components/PaperCard";
import { PaperFilters } from "../components/PaperFilters";

type Tab = "all" | "failed";
type Toast = { type: "ok" | "err"; text: string };

export function PapersPage() {
  const [papers, setPapers] = useState<ScoredPaper[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("all");
  const [params, setParams] = useState<ListPapersParams>({
    sort_by: "qscore",
    sort_order: "desc",
  });

  const [selectedFailed, setSelectedFailed] = useState<Set<string>>(new Set());
  const [retrying, setRetrying] = useState(false);
  const [retryingDoi, setRetryingDoi] = useState<string | null>(null);
  const [toast, setToast] = useState<Toast | null>(null);

  // Auto-dismiss toast
  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 4000);
    return () => clearTimeout(t);
  }, [toast]);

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

  const failedPapers = papers.filter(
    (p) => p.status === PaperStatus.FAILED || p.status === PaperStatus.PAYWALL_LOCKED
  );
  const displayPapers = tab === "failed" ? failedPapers : papers;

  const toggleFailed = (doi: string) => {
    setSelectedFailed((prev) => {
      const next = new Set(prev);
      next.has(doi) ? next.delete(doi) : next.add(doi);
      return next;
    });
  };

  const selectAllFailed = () => {
    if (selectedFailed.size === failedPapers.length) {
      setSelectedFailed(new Set());
    } else {
      setSelectedFailed(new Set(failedPapers.map((p) => p.metadata.doi)));
    }
  };

  const handleBatchRetry = async () => {
    if (selectedFailed.size === 0) return;
    const count = selectedFailed.size;
    setRetrying(true);
    setToast(null);
    try {
      await batchRetryDownloads(Array.from(selectedFailed));
      setToast({ type: "ok", text: `已提交 ${count} 篇论文重新下载` });
      setSelectedFailed(new Set());
      setTimeout(() => fetchPapers(params), 1500);
    } catch (err) {
      setToast({ type: "err", text: err instanceof Error ? err.message : "批量重试失败" });
    } finally {
      setRetrying(false);
    }
  };

  const handleSingleRetry = async (doi: string) => {
    setRetryingDoi(doi);
    setToast(null);
    try {
      await retryDownload(doi);
      setToast({ type: "ok", text: "已提交重新下载，请稍候..." });
      setTimeout(() => fetchPapers(params), 1500);
    } catch (err) {
      setToast({ type: "err", text: err instanceof Error ? err.message : "重试失败" });
    } finally {
      setRetryingDoi(null);
    }
  };

  return (
    <div className="space-y-3">
      {/* Toast notification */}
      {toast && (
        <div
          className={`fixed top-14 right-4 z-50 px-4 py-2.5 rounded-lg shadow-lg text-xs font-medium animate-slide-in ${
            toast.type === "ok"
              ? "bg-green-500 text-white"
              : "bg-red-500 text-white"
          }`}
        >
          {toast.type === "ok" ? "✅ " : "❌ "}{toast.text}
        </div>
      )}

      {/* Header row: tabs + stats */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-1">
          <button
            onClick={() => setTab("all")}
            className={`px-3 py-1.5 rounded text-xs font-medium transition-colors ${
              tab === "all" ? "bg-blue-50 text-blue-700" : "text-gray-500 hover:bg-gray-100"
            }`}
          >
            全部 ({papers.length})
          </button>
          <button
            onClick={() => setTab("failed")}
            className={`px-3 py-1.5 rounded text-xs font-medium transition-colors ${
              tab === "failed"
                ? "bg-red-50 text-red-700"
                : failedPapers.length > 0
                  ? "text-red-500 hover:bg-red-50"
                  : "text-gray-500 hover:bg-gray-100"
            }`}
          >
            失败 ({failedPapers.length})
          </button>
        </div>

        {/* Batch retry controls */}
        {tab === "failed" && failedPapers.length > 0 && (
          <div className="flex items-center gap-2">
            <button
              onClick={selectAllFailed}
              className="text-xs text-gray-500 hover:text-gray-700 underline"
            >
              {selectedFailed.size === failedPapers.length ? "取消全选" : `全选 (${failedPapers.length})`}
            </button>
            <button
              onClick={handleBatchRetry}
              disabled={retrying || selectedFailed.size === 0}
              className={`px-3 py-1.5 text-white text-xs rounded transition-all ${
                selectedFailed.size === 0
                  ? "bg-gray-300 cursor-not-allowed"
                  : retrying
                    ? "bg-orange-400 cursor-wait"
                    : "bg-red-500 hover:bg-red-600 shadow-sm"
              }`}
            >
              {retrying ? (
                <span className="flex items-center gap-1.5">
                  <span className="w-3 h-3 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                  重试中...
                </span>
              ) : selectedFailed.size > 0 ? (
                `批量重试 (${selectedFailed.size})`
              ) : (
                "请先选择论文"
              )}
            </button>
          </div>
        )}
      </div>

      {/* Filters */}
      <PaperFilters params={params} onChange={setParams} />

      {/* Error */}
      {error && (
        <p className="text-xs text-red-600 bg-red-50 px-3 py-1.5 rounded" role="alert">{error}</p>
      )}

      {/* Loading */}
      {loading && (
        <div className="flex items-center justify-center gap-2 py-8">
          <span className="w-4 h-4 border-2 border-blue-200 border-t-blue-600 rounded-full animate-spin" />
          <span className="text-xs text-gray-400">加载中...</span>
        </div>
      )}

      {/* Empty state */}
      {!loading && displayPapers.length === 0 && (
        <div className="text-center text-gray-400 py-12">
          <p className="text-sm">{tab === "failed" ? "没有失败的下载 🎉" : "暂无论文"}</p>
          <p className="text-xs mt-1">提交抓取任务后，论文会出现在这里</p>
        </div>
      )}

      {/* Paper grid */}
      {!loading && displayPapers.length > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3" data-testid="paper-list">
          {displayPapers.map((paper) => (
            <div key={paper.metadata.doi} className="relative">
              {/* Checkbox overlay for failed tab */}
              {tab === "failed" && (
                <label className="absolute top-2 right-2 z-10 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={selectedFailed.has(paper.metadata.doi)}
                    onChange={() => toggleFailed(paper.metadata.doi)}
                    className="rounded border-gray-300 w-4 h-4"
                  />
                </label>
              )}
              {/* Loading overlay for single retry */}
              {retryingDoi === paper.metadata.doi && (
                <div className="absolute inset-0 bg-white/70 z-10 flex items-center justify-center rounded-lg">
                  <span className="flex items-center gap-1.5 text-xs text-blue-600">
                    <span className="w-3.5 h-3.5 border-2 border-blue-200 border-t-blue-600 rounded-full animate-spin" />
                    重试中...
                  </span>
                </div>
              )}
              <PaperCard
                paper={paper}
                onRetry={handleSingleRetry}
              />
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
