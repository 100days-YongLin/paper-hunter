/**
 * Compact inline paper filter bar.
 */

import { useEffect, useRef, useState } from "react";
import type { ListPapersParams } from "../types";

export interface PaperFiltersProps {
  params: ListPapersParams;
  onChange: (params: ListPapersParams) => void;
}

const DEBOUNCE_MS = 300;

export function PaperFilters({ params, onChange }: PaperFiltersProps) {
  const [searchText, setSearchText] = useState(params.search ?? "");
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    if (debounceRef.current) clearTimeout(debounceRef.current);
    debounceRef.current = setTimeout(() => {
      const trimmed = searchText.trim();
      if (trimmed !== (params.search ?? "")) {
        onChange({ ...params, search: trimmed || undefined });
      }
    }, DEBOUNCE_MS);
    return () => { if (debounceRef.current) clearTimeout(debounceRef.current); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchText]);

  return (
    <div className="flex flex-wrap items-center gap-2" data-testid="paper-filters">
      {/* Search */}
      <input
        id="paper-search"
        type="text"
        value={searchText}
        onChange={(e) => setSearchText(e.target.value)}
        placeholder="🔍 搜索标题/作者..."
        className="border rounded px-2.5 py-1.5 text-xs w-48 focus:ring-1 focus:ring-blue-300 focus:outline-none"
        data-testid="search-input"
      />

      {/* Venue */}
      <input
        type="text"
        value={params.venue ?? ""}
        onChange={(e) => onChange({ ...params, venue: e.target.value || undefined })}
        placeholder="会议"
        className="border rounded px-2 py-1.5 text-xs w-20"
        data-testid="venue-input"
      />

      {/* Year */}
      <input
        type="number"
        value={params.year ?? ""}
        onChange={(e) => {
          const n = parseInt(e.target.value, 10);
          onChange({ ...params, year: isNaN(n) ? undefined : n });
        }}
        placeholder="年份"
        className="border rounded px-2 py-1.5 text-xs w-16"
        data-testid="year-input"
      />

      {/* Q-Score range */}
      <div className="flex items-center gap-1 text-xs text-gray-500">
        <span>Q:</span>
        <input
          type="number"
          value={params.min_qscore ?? ""}
          onChange={(e) => {
            const n = parseInt(e.target.value, 10);
            onChange({ ...params, min_qscore: isNaN(n) ? undefined : n });
          }}
          placeholder="0"
          min={0} max={100}
          className="border rounded px-1.5 py-1.5 text-xs w-12"
          data-testid="min-qscore-input"
        />
        <span>-</span>
        <input
          type="number"
          value={params.max_qscore ?? ""}
          onChange={(e) => {
            const n = parseInt(e.target.value, 10);
            onChange({ ...params, max_qscore: isNaN(n) ? undefined : n });
          }}
          placeholder="100"
          min={0} max={100}
          className="border rounded px-1.5 py-1.5 text-xs w-12"
          data-testid="max-qscore-input"
        />
      </div>

      {/* Sort */}
      <select
        value={params.sort_by ?? "qscore"}
        onChange={(e) => onChange({ ...params, sort_by: e.target.value as ListPapersParams["sort_by"] })}
        className="border rounded px-2 py-1.5 text-xs"
        data-testid="sort-by-select"
      >
        <option value="qscore">Q-Score</option>
        <option value="year">年份</option>
        <option value="citations">引用数</option>
      </select>
      <button
        onClick={() => onChange({ ...params, sort_order: params.sort_order === "asc" ? "desc" : "asc" })}
        className="border rounded px-2 py-1.5 text-xs hover:bg-gray-50"
        title={params.sort_order === "asc" ? "升序" : "降序"}
        data-testid="sort-order-btn"
      >
        {params.sort_order === "asc" ? "↑" : "↓"}
      </button>
    </div>
  );
}
