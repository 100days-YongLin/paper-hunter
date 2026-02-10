/**
 * Subscription list component.
 *
 * Fetches and displays all subscriptions with venue_key/ISSN, keywords,
 * last_updated, and paper_count. Provides delete functionality with
 * confirmation.
 *
 * Requirements: 15.1, 15.3
 */

import { useEffect, useState } from "react";
import { listSubscriptions, deleteSubscription } from "../api/client";
import type { Subscription } from "../types";

export interface SubscriptionListProps {
  /** Increment to trigger a refresh. */
  refreshTrigger?: number;
}

export function SubscriptionList({ refreshTrigger }: SubscriptionListProps) {
  const [subscriptions, setSubscriptions] = useState<Subscription[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;

    async function fetchSubscriptions() {
      setLoading(true);
      setError(null);
      try {
        const data = await listSubscriptions();
        if (!cancelled) {
          setSubscriptions(data);
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "加载订阅列表失败");
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }

    fetchSubscriptions();

    return () => {
      cancelled = true;
    };
  }, [refreshTrigger]);

  const handleDeleteClick = (id: string) => {
    setConfirmDeleteId(id);
  };

  const handleConfirmDelete = async () => {
    if (!confirmDeleteId) return;
    setDeletingId(confirmDeleteId);
    setConfirmDeleteId(null);
    try {
      await deleteSubscription(confirmDeleteId);
      setSubscriptions((prev) => prev.filter((s) => s.id !== confirmDeleteId));
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除订阅失败");
    } finally {
      setDeletingId(null);
    }
  };

  const handleCancelDelete = () => {
    setConfirmDeleteId(null);
  };

  /** Format ISO datetime to a readable string. */
  const formatTime = (iso: string | null | undefined) => {
    if (!iso) return "从未更新";
    try {
      return new Date(iso).toLocaleString("zh-CN");
    } catch {
      return iso;
    }
  };

  if (loading) {
    return (
      <div className="bg-white rounded-lg shadow p-6">
        <h3 className="text-lg font-semibold text-gray-900 mb-4">订阅列表</h3>
        <p className="text-sm text-gray-500" data-testid="loading">加载中...</p>
      </div>
    );
  }

  if (error) {
    return (
      <div className="bg-white rounded-lg shadow p-6">
        <h3 className="text-lg font-semibold text-gray-900 mb-4">订阅列表</h3>
        <p className="text-sm text-red-600" role="alert">{error}</p>
      </div>
    );
  }

  return (
    <div className="bg-white rounded-lg shadow p-6">
      <h3 className="text-lg font-semibold text-gray-900 mb-4">订阅列表</h3>

      {/* Confirmation dialog */}
      {confirmDeleteId && (
        <div
          className="mb-4 bg-yellow-50 border border-yellow-200 rounded-lg p-3 flex items-center justify-between"
          data-testid="confirm-dialog"
        >
          <span className="text-sm text-yellow-700">确定要删除此订阅吗？已下载的论文将保留。</span>
          <div className="flex gap-2">
            <button
              onClick={handleConfirmDelete}
              className="px-3 py-1 bg-red-600 text-white text-sm rounded hover:bg-red-700"
              data-testid="confirm-delete-btn"
            >
              确认删除
            </button>
            <button
              onClick={handleCancelDelete}
              className="px-3 py-1 bg-gray-200 text-gray-700 text-sm rounded hover:bg-gray-300"
              data-testid="cancel-delete-btn"
            >
              取消
            </button>
          </div>
        </div>
      )}

      {subscriptions.length === 0 ? (
        <p className="text-sm text-gray-500" data-testid="empty-state">暂无订阅</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm" data-testid="subscription-table">
            <thead>
              <tr className="border-b text-left text-gray-500">
                <th className="pb-2 pr-4">来源</th>
                <th className="pb-2 pr-4">关键词</th>
                <th className="pb-2 pr-4">上次更新</th>
                <th className="pb-2 pr-4">论文数量</th>
                <th className="pb-2">操作</th>
              </tr>
            </thead>
            <tbody>
              {subscriptions.map((sub) => (
                <tr key={sub.id} className="border-b last:border-b-0" data-testid={`subscription-row-${sub.id}`}>
                  <td className="py-3 pr-4 text-gray-700">
                    {sub.venue_key || sub.issn || "—"}
                  </td>
                  <td className="py-3 pr-4 text-gray-700">
                    {sub.keywords.length > 0 ? sub.keywords.join(", ") : "—"}
                  </td>
                  <td className="py-3 pr-4 text-gray-500 text-xs">
                    {formatTime(sub.last_updated)}
                  </td>
                  <td className="py-3 pr-4 text-gray-700">
                    {sub.paper_count}
                  </td>
                  <td className="py-3">
                    <button
                      onClick={() => handleDeleteClick(sub.id)}
                      disabled={deletingId === sub.id}
                      className="px-3 py-1 bg-red-50 text-red-600 text-xs rounded hover:bg-red-100 disabled:opacity-50"
                      data-testid={`delete-btn-${sub.id}`}
                    >
                      {deletingId === sub.id ? "删除中..." : "删除"}
                    </button>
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
