/**
 * Task submission form component.
 *
 * Allows users to create a new paper-fetching task by specifying:
 * - Source type: Conference (venue_key) or Journal (ISSN)
 * - Keywords (comma-separated)
 * - Research topic description
 *
 * Requirements: 13.1, 13.2
 */

import { useState } from "react";
import { createTask } from "../api/client";
import type { CreateTaskRequest } from "../types";

type SourceType = "conference" | "journal";

export interface TaskFormProps {
  /** Called after a task is successfully created. */
  onTaskCreated?: () => void;
}

export function TaskForm({ onTaskCreated }: TaskFormProps) {
  const [sourceType, setSourceType] = useState<SourceType>("conference");
  const [venueKey, setVenueKey] = useState("");
  const [issn, setIssn] = useState("");
  const [keywords, setKeywords] = useState("");
  const [researchTopic, setResearchTopic] = useState("");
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

      const request: CreateTaskRequest = {
        keywords: keywordList.length > 0 ? keywordList : undefined,
        research_topic: researchTopic.trim() || undefined,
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

      const response = await createTask(request);
      setFeedback({
        type: "success",
        message: `任务已创建！ID: ${response.id}`,
      });

      // Reset form
      setVenueKey("");
      setIssn("");
      setKeywords("");
      setResearchTopic("");

      onTaskCreated?.();
    } catch (err) {
      setFeedback({
        type: "error",
        message: err instanceof Error ? err.message : "任务创建失败",
      });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="bg-white rounded-lg shadow p-6 space-y-4">
      <h3 className="text-lg font-semibold text-gray-900">提交抓取任务</h3>

      {/* Source type toggle */}
      <div>
        <label className="block text-sm font-medium text-gray-700 mb-2">
          数据来源
        </label>
        <div className="flex gap-4">
          <label className="flex items-center gap-2 cursor-pointer">
            <input
              type="radio"
              name="sourceType"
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
              name="sourceType"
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
          <label htmlFor="venue-key" className="block text-sm font-medium text-gray-700 mb-1">
            会议 Key
          </label>
          <input
            id="venue-key"
            type="text"
            value={venueKey}
            onChange={(e) => setVenueKey(e.target.value)}
            placeholder="例如: conf/chi/chi2024"
            className="w-full border border-gray-300 rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
          />
        </div>
      ) : (
        <div>
          <label htmlFor="issn" className="block text-sm font-medium text-gray-700 mb-1">
            期刊 ISSN
          </label>
          <input
            id="issn"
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
        <label htmlFor="keywords" className="block text-sm font-medium text-gray-700 mb-1">
          关键词（逗号分隔）
        </label>
        <input
          id="keywords"
          type="text"
          value={keywords}
          onChange={(e) => setKeywords(e.target.value)}
          placeholder="例如: LLM, HCI, user study"
          className="w-full border border-gray-300 rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
        />
      </div>

      {/* Research topic textarea */}
      <div>
        <label htmlFor="research-topic" className="block text-sm font-medium text-gray-700 mb-1">
          研究方向描述
        </label>
        <textarea
          id="research-topic"
          value={researchTopic}
          onChange={(e) => setResearchTopic(e.target.value)}
          placeholder="描述您的研究方向，用于 LLM 语义相关性评估..."
          rows={3}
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
        {submitting ? "提交中..." : "提交任务"}
      </button>
    </form>
  );
}
