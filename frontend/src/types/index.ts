/**
 * TypeScript type definitions matching backend Pydantic models.
 *
 * These types mirror the data models defined in `backend/models.py` and the
 * request/response schemas in `backend/main.py`.
 */

// ---------------------------------------------------------------------------
// Enums
// ---------------------------------------------------------------------------

/**
 * Paper processing status.
 *
 * Mirrors `backend.models.PaperStatus`.
 */
export enum PaperStatus {
  AUTO_DOWNLOAD = "auto_download",
  PENDING_REVIEW = "pending_review",
  FOLDED = "folded",
  DOWNLOADING = "downloading",
  DOWNLOADED = "downloaded",
  PAYWALL_LOCKED = "paywall_locked",
  FAILED = "failed",
}

// ---------------------------------------------------------------------------
// Core data models
// ---------------------------------------------------------------------------

/**
 * Structured metadata for a single paper.
 *
 * Mirrors `backend.models.PaperMetadata`.
 */
export interface PaperMetadata {
  doi: string;
  title: string;
  authors: string[];
  year: number;
  venue: string;
  source: string; // "dblp" | "crossref"
  abstract?: string | null;
  citation_count?: number | null;
}

/**
 * Weights for Q-Score calculation.
 *
 * Mirrors `backend.models.QScoreWeights`.
 */
export interface QScoreWeights {
  relevance: number;
  citation: number;
  recency: number;
  venue: number;
}

/**
 * Breakdown of a paper's Q-Score into individual components.
 *
 * Mirrors `backend.models.QScoreBreakdown`.
 */
export interface QScoreBreakdown {
  relevance: number;
  citation_normalized: number;
  recency: number;
  venue: number;
  total: number;
}

/**
 * A paper with its computed Q-Score and processing status.
 *
 * Mirrors `backend.models.ScoredPaper`.
 */
export interface ScoredPaper {
  metadata: PaperMetadata;
  qscore: QScoreBreakdown;
  status: PaperStatus;
  relevance_reason?: string | null;
  summary?: string | null;
  topic_tag?: string | null;
  pdf_path?: string | null;
  filename?: string | null;
}

/**
 * A paper-fetching task submitted by the user.
 *
 * Mirrors `backend.models.FetchTask`.
 */
export interface FetchTask {
  id: string;
  venue_key?: string | null;
  issn?: string | null;
  keywords: string[];
  research_topic?: string | null;
  weights: QScoreWeights;
  created_at: string; // ISO 8601 datetime string
  status: string; // "pending" | "running" | "completed" | "failed"
}

/**
 * Real-time progress counters for a running task.
 *
 * Mirrors `backend.models.TaskProgress`.
 */
export interface TaskProgress {
  task_id: string;
  discovered: number;
  downloading: number;
  completed: number;
  failed: number;
  total: number;
  status: string; // "running" | "fetching" | "filtering" | "ranking" | "downloading" | "done" | "error" | "no_results"
  message: string;
}

/**
 * A user subscription for periodic paper checking.
 *
 * Mirrors `backend.models.Subscription`.
 */
export interface Subscription {
  id: string;
  venue_key?: string | null;
  issn?: string | null;
  keywords: string[];
  research_topic?: string | null;
  cron_expression?: string | null;
  interval_hours?: number | null;
  last_updated?: string | null; // ISO 8601 datetime string
  paper_count: number;
}

// ---------------------------------------------------------------------------
// API request / response types
// ---------------------------------------------------------------------------

/**
 * Request body for POST /api/tasks.
 *
 * Mirrors `backend.main.CreateTaskRequest`.
 */
export interface CreateTaskRequest {
  venue_key?: string | null;
  issn?: string | null;
  keywords?: string[];
  research_topic?: string | null;
  weights?: QScoreWeights;
}

/**
 * Response body for POST /api/tasks.
 *
 * Mirrors `backend.main.CreateTaskResponse`.
 */
export interface CreateTaskResponse {
  id: string;
  status: string;
}

/**
 * Request body for POST /api/tasks/{id}/approve.
 *
 * Mirrors `backend.main.ApproveRequest`.
 */
export interface ApproveRequest {
  dois: string[];
}

/**
 * Response body for POST /api/tasks/{id}/approve.
 */
export interface ApproveResponse {
  task_id: string;
  approved_count: number;
  dois: string[];
}

/**
 * Request body for POST /api/subscriptions.
 *
 * Mirrors `backend.main.CreateSubscriptionRequest`.
 */
export interface CreateSubscriptionRequest {
  venue_key?: string | null;
  issn?: string | null;
  keywords?: string[];
  research_topic?: string | null;
  cron_expression?: string | null;
  interval_hours?: number | null;
}

/**
 * Query parameters for GET /api/papers.
 */
export interface ListPapersParams {
  search?: string;
  venue?: string;
  year?: number;
  min_qscore?: number;
  max_qscore?: number;
  topic_tag?: string;
  sort_by?: "qscore" | "year" | "citations";
  sort_order?: "desc" | "asc";
}

/**
 * Response body for POST /api/papers/{doi}/retry.
 */
export interface RetryResponse {
  doi: string;
  status: string;
}

/**
 * Response body for DELETE /api/subscriptions/{id}.
 */
export interface DeleteSubscriptionResponse {
  id: string;
  deleted: boolean;
}
