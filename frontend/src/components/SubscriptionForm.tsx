/**
 * Subscription form component.
 *
 * Allows users to add a new subscription by specifying:
 * - Source type: Conference (venue_key) or Journal (ISSN)
 * - Keywords (comma-separated)
 * - Research topic description
 * - Interval hours (for scheduling)
 *
 * Requirements: 15.2
 */

import { useState } from "react";
import { createSubscription } from "../api/client";
import type { CreateSubscriptionRequest } from "../types";

type SourceType = "conference" | "journal";

export interface SubscriptionFormProps {
  /** Called after a subscription is successfully created. */
  onSubscriptionCreated?: () => void;
}

export function SubscriptionForm({ onSubscriptionCreated }: SubscriptionFormProps) {
  const [sourceType, setSourceType] = useState<SourceType>("conference");
  const [venueKey, setVenueKey] = useState("");
  const [issn, setIssn] = useState("");
  const [keywords, setKeywords] = useState("");
  const [researchTopic, setResearchTopic] = useState("");
  const [intervalHours, setIntervalHours] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [feedback, setFeedback] = useState<{
    type: "success" | "error";
    message: string;
  } | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setFeedback(null);
    setSubmitting(true);

    try {
      const keywordList = keywords
        .split(",")
        .map((k) => k.trim())
        .filter((k) => k.length > 0);

      const request: CreateSubscriptionRequest = {
        keywords: keywordList.length > 0 ? keywordList : undefined,
        research_topic: researchTopic.trim() || undefined,
        interval_hours: intervalHours ? parseInt(intervalHours, 10) : undefined,
      };

      if (sourceType === "conference") {
        if (!venueKey.trim()) {
          setFeedback({ type: "error", message: "请输入会议 Key（如 conf/chi/chi2024）" });
          setSubmitting(false);
          return;
        }
        request.venue_key = venueKey.trim();
      } else {
        if (!issn.trim()) {
          setFeedback({ type: "error", message: "请输入期刊 ISSN" });
          setSubmitting(false);
          return;
        }
        request.issn = issn.trim();
      }

      await createSubscription(request);
      setFeedback({
        type: "success",
        message: "订阅已创建！系统将立即触发首次抓取。",
      });

      // Reset form
      setVenueKey("");
      setIssn("");
      setKeywords("");
      setResearchTopic("");
      setIntervalHours("");

      onSubscriptionCreated?.();
    } catch (err) {
      setFeedback({
        type: "error",
        message: err instanceof Error ? err.message : "订阅创建失败",
      });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="bg-white rounded-lg shadow p-6 space-y-4" data-testid="subscription-form">
      <h3 className="text-lg font-semibold text-gray-900">添加订阅</h3>

      {/* Source type toggle */}
      <div>
        <label className="block text-sm font-medium text-gray-700 mb-2">
          数据来源
        </label>
        <div className="flex gap-4">
          <label className="flex items-center gap-2 cursor-pointer">
            <input
              type="radio"
              name="subSourceType"
              value="conference"
              checked={sourceType === "conference"}
              onChange={() => setSourceType("conference")}
              className="text-blue-600"
            />
            <span className="text-sm text-gray-700">会议 (Conference)</span>
          </label>
          <label className="flex items-center gap-2 cursor-pointer">
            <input
              type="radio"
              name="subSourceType"
              value="journal"
              checked={sourceType === "journal"}
              onChange={() => setSourceType("journal")}
              className="text-blue-600"
            />
            <span className="text-sm text-gray-700">期刊 (Journal)</span>
          </label>
        </div>
      </div>

      {/* Venue key or ISSN input */}
      {sourceType === "conference" ? (
        <div>
          <label htmlFor="sub-venue-key" className="block text-sm font-medium text-gray-700 mb-1">
            会议 Key
          </label>
          <input
            id="sub-venue-key"
            type="text"
            value={venueKey}
            onChange={(e) => setVenueKey(e.target.value)}
            placeholder="例如: conf/chi/chi2024"
            className="w-full border border-gray-300 rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
          />
        </div>
      ) : (
        <div>
          <label htmlFor="sub-issn" className="block text-sm font-medium text-gray-700 mb-1">
            期刊 ISSN
          </label>
          <input
            id="sub-issn"
            type="text"
            value={issn}
            onChange={(e) => setIssn(e.target.value)}
            placeholder="例如: 1234-5678"
            className="w-full border border-gray-300 rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
          />
        </div>
      )}

      {/* Keywords input */}
      <div>
        <label htmlFor="sub-keywords" className="block text-sm font-medium text-gray-700 mb-1">
          关键词（逗号分隔）
        </label>
        <input
          id="sub-keywords"
          type="text"
          value={keywords}
          onChange={(e) => setKeywords(e.target.value)}
          placeholder="例如: LLM, HCI, user study"
          className="w-full border border-gray-300 rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
        />
      </div>

      {/* Research topic textarea */}
      <div>
        <label htmlFor="sub-research-topic" className="block text-sm font-medium text-gray-700 mb-1">
          研究方向描述
        </label>
        <textarea
          id="sub-research-topic"
          value={researchTopic}
          onChange={(e) => setResearchTopic(e.target.value)}
          placeholder="描述您的研究方向..."
          rows={2}
          className="w-full border border-gray-300 rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
        />
      </div>

      {/* Interval hours input */}
      <div>
        <label htmlFor="sub-interval" className="block text-sm font-medium text-gray-700 mb-1">
          更新间隔（小时）
        </label>
        <input
          id="sub-interval"
          type="number"
          min="1"
          value={intervalHours}
          onChange={(e) => setIntervalHours(e.target.value)}
          placeholder="例如: 24"
          className="w-full border border-gray-300 rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
        />
      </div>

      {/* Feedback message */}
      {feedback && (
        <div
          role="alert"
          className={`text-sm px-3 py-2 rounded ${
            feedback.type === "success"
              ? "bg-green-50 text-green-700 border border-green-200"
              : "bg-red-50 text-red-700 border border-red-200"
          }`}
        >
          {feedback.message}
        </div>
      )}

      {/* Submit button */}
      <button
        type="submit"
        disabled={submitting}
        className="w-full bg-blue-600 text-white py-2 px-4 rounded-md text-sm font-medium hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
      >
        {submitting ? "创建中..." : "添加订阅"}
      </button>
    </form>
  );
}
