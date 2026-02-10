/**
 * Paper filter bar component — provides search, filtering, and sorting controls.
 *
 * Requirements: 14.2, 14.3, 14.5
 */

import { useEffect, useRef, useState } from "react";
import type { ListPapersParams } from "../types";

export interface PaperFiltersProps {
  /** Current filter/sort parameters */
  params: ListPapersParams;
  /** Called when any filter/sort parameter changes */
  onChange: (params: ListPapersParams) => void;
}

/** Debounce delay for search input (ms) */
const DEBOUNCE_MS = 300;

export function PaperFilters({ params, onChange }: PaperFiltersProps) {
  const [searchText, setSearchText] = useState(params.search ?? "");
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Debounced search
  useEffect(() => {
    if (debounceRef.current) clearTimeout(debounceRef.current);
    debounceRef.current = setTimeout(() => {
      const trimmed = searchText.trim();
      if (trimmed !== (params.search ?? "")) {
        onChange({ ...params, search: trimmed || undefined });
      }
    }, DEBOUNCE_MS);
    return () => {
      if (debounceRef.current) clearTimeout(debounceRef.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchText]);

  const handleVenueChange = (value: string) => {
    onChange({ ...params, venue: value || undefined });
  };

  const handleYearChange = (value: string) => {
    const num = parseInt(value, 10);
    onChange({ ...params, year: isNaN(num) ? undefined : num });
  };

  const handleMinQscoreChange = (value: string) => {
    const num = parseInt(value, 10);
    onChange({ ...params, min_qscore: isNaN(num) ? undefined : num });
  };

  const handleMaxQscoreChange = (value: string) => {
    const num = parseInt(value, 10);
    onChange({ ...params, max_qscore: isNaN(num) ? undefined : num });
  };

  const handleTopicTagChange = (value: string) => {
    onChange({ ...params, topic_tag: value || undefined });
  };

  const handleSortByChange = (value: string) => {
    onChange({
      ...params,
      sort_by: (value || undefined) as ListPapersParams["sort_by"],
    });
  };

  const handleSortOrderToggle = () => {
    onChange({
      ...params,
      sort_order: params.sort_order === "asc" ? "desc" : "asc",
    });
  };

  return (
    <div className="bg-white rounded-lg shadow p-4 space-y-3" data-testid="paper-filters">
      {/* Search bar */}
      <div>
        <label htmlFor="paper-search" className="block text-xs font-medium text-gray-700 mb-1">
          搜索（标题/作者）
        </label>
        <input
          id="paper-search"
          type="text"
          value={searchText}
          onChange={(e) => setSearchText(e.target.value)}
          placeholder="输入关键词搜索..."
          className="w-full border rounded px-3 py-1.5 text-sm"
          data-testid="search-input"
        />
      </div>

      {/* Filter row */}
      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
        {/* Venue */}
        <div>
          <label htmlFor="filter-venue" className="block text-xs font-medium text-gray-700 mb-1">
            会议/期刊
          </label>
          <input
            id="filter-venue"
            type="text"
            value={params.venue ?? ""}
            onChange={(e) => handleVenueChange(e.target.value)}
            placeholder="如 CHI"
            className="w-full border rounded px-2 py-1.5 text-sm"
            data-testid="venue-input"
          />
        </div>

        {/* Year */}
        <div>
          <label htmlFor="filter-year" className="block text-xs font-medium text-gray-700 mb-1">
            年份
          </label>
          <input
            id="filter-year"
            type="number"
            value={params.year ?? ""}
            onChange={(e) => handleYearChange(e.target.value)}
            placeholder="如 2024"
            className="w-full border rounded px-2 py-1.5 text-sm"
            data-testid="year-input"
          />
        </div>

        {/* Q-Score min */}
        <div>
          <label htmlFor="filter-min-qscore" className="block text-xs font-medium text-gray-700 mb-1">
            Q-Score 最低
          </label>
          <input
            id="filter-min-qscore"
            type="number"
            value={params.min_qscore ?? ""}
            onChange={(e) => handleMinQscoreChange(e.target.value)}
            placeholder="0"
            min={0}
            max={100}
            className="w-full border rounded px-2 py-1.5 text-sm"
            data-testid="min-qscore-input"
          />
        </div>

        {/* Q-Score max */}
        <div>
          <label htmlFor="filter-max-qscore" className="block text-xs font-medium text-gray-700 mb-1">
            Q-Score 最高
          </label>
          <input
            id="filter-max-qscore"
            type="number"
            value={params.max_qscore ?? ""}
            onChange={(e) => handleMaxQscoreChange(e.target.value)}
            placeholder="100"
            min={0}
            max={100}
            className="w-full border rounded px-2 py-1.5 text-sm"
            data-testid="max-qscore-input"
          />
        </div>

        {/* Topic tag */}
        <div>
          <label htmlFor="filter-topic" className="block text-xs font-medium text-gray-700 mb-1">
            主题标签
          </label>
          <input
            id="filter-topic"
            type="text"
            value={params.topic_tag ?? ""}
            onChange={(e) => handleTopicTagChange(e.target.value)}
            placeholder="如 方法类"
            className="w-full border rounded px-2 py-1.5 text-sm"
            data-testid="topic-input"
          />
        </div>

        {/* Sort controls */}
        <div>
          <label htmlFor="sort-by" className="block text-xs font-medium text-gray-700 mb-1">
            排序方式
          </label>
          <div className="flex gap-1">
            <select
              id="sort-by"
              value={params.sort_by ?? "qscore"}
              onChange={(e) => handleSortByChange(e.target.value)}
              className="flex-1 border rounded px-2 py-1.5 text-sm"
              data-testid="sort-by-select"
            >
              <option value="qscore">Q-Score</option>
              <option value="year">年份</option>
              <option value="citations">引用数</option>
            </select>
            <button
              onClick={handleSortOrderToggle}
              className="border rounded px-2 py-1.5 text-sm hover:bg-gray-50"
              title={params.sort_order === "asc" ? "升序" : "降序"}
              data-testid="sort-order-btn"
            >
              {params.sort_order === "asc" ? "↑" : "↓"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
