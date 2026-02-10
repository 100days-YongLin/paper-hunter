/**
 * REST API client for AutoPaper Hunter backend.
 *
 * Uses the native `fetch` API. All functions throw on non-OK HTTP responses.
 *
 * Requirements: 13.1
 */

import type {
  ApproveResponse,
  CreateSubscriptionRequest,
  CreateTaskRequest,
  CreateTaskResponse,
  DeleteSubscriptionResponse,
  FetchTask,
  ListPapersParams,
  RetryResponse,
  ScoredPaper,
  Subscription,
} from "../types";

// ---------------------------------------------------------------------------
// Base URLs
// ---------------------------------------------------------------------------

export const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";

export const WS_BASE_URL =
  import.meta.env.VITE_WS_BASE_URL ?? "ws://localhost:8000";

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/**
 * Thin wrapper around `fetch` that throws on non-OK responses.
 */
async function request<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const url = `${API_BASE_URL}${path}`;
  const res = await fetch(url, {
    headers: {
      "Content-Type": "application/json",
      ...options.headers,
    },
    ...options,
  });

  if (!res.ok) {
    const body = await res.text();
    throw new Error(`HTTP ${res.status}: ${body}`);
  }

  // DELETE may return 204 with no body
  const text = await res.text();
  return text ? (JSON.parse(text) as T) : ({} as T);
}

// ---------------------------------------------------------------------------
// Task endpoints
// ---------------------------------------------------------------------------

/**
 * Create a new fetch task.
 *
 * POST /api/tasks
 */
export async function createTask(
  data: CreateTaskRequest,
): Promise<CreateTaskResponse> {
  return request<CreateTaskResponse>("/api/tasks", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

/**
 * List all tasks.
 *
 * GET /api/tasks
 */
export async function listTasks(): Promise<FetchTask[]> {
  return request<FetchTask[]>("/api/tasks");
}

/**
 * Get a single task by ID.
 *
 * GET /api/tasks/{id}
 */
export async function getTask(id: string): Promise<FetchTask> {
  return request<FetchTask>(`/api/tasks/${encodeURIComponent(id)}`);
}

/**
 * Approve pending-review papers for a task.
 *
 * POST /api/tasks/{id}/approve
 */
export async function approvePapers(
  taskId: string,
  dois: string[],
): Promise<ApproveResponse> {
  return request<ApproveResponse>(
    `/api/tasks/${encodeURIComponent(taskId)}/approve`,
    {
      method: "POST",
      body: JSON.stringify({ dois }),
    },
  );
}

// ---------------------------------------------------------------------------
// Paper endpoints
// ---------------------------------------------------------------------------

/**
 * List papers with optional search, filtering, and sorting.
 *
 * GET /api/papers
 */
export async function listPapers(
  params?: ListPapersParams,
): Promise<ScoredPaper[]> {
  const searchParams = new URLSearchParams();

  if (params) {
    if (params.search) searchParams.set("search", params.search);
    if (params.venue) searchParams.set("venue", params.venue);
    if (params.year !== undefined)
      searchParams.set("year", String(params.year));
    if (params.min_qscore !== undefined)
      searchParams.set("min_qscore", String(params.min_qscore));
    if (params.max_qscore !== undefined)
      searchParams.set("max_qscore", String(params.max_qscore));
    if (params.topic_tag) searchParams.set("topic_tag", params.topic_tag);
    if (params.sort_by) searchParams.set("sort_by", params.sort_by);
    if (params.sort_order) searchParams.set("sort_order", params.sort_order);
  }

  const qs = searchParams.toString();
  const path = qs ? `/api/papers?${qs}` : "/api/papers";
  return request<ScoredPaper[]>(path);
}

/**
 * Get the URL for a paper's PDF preview.
 *
 * Returns the URL string (does not fetch the PDF itself).
 *
 * GET /api/papers/{doi}/pdf
 */
export function getPaperPdfUrl(doi: string): string {
  return `${API_BASE_URL}/api/papers/${encodeURIComponent(doi)}/pdf`;
}

/**
 * Retry a failed paper download.
 *
 * POST /api/papers/{doi}/retry
 */
export async function retryDownload(doi: string): Promise<RetryResponse> {
  return request<RetryResponse>(
    `/api/papers/${encodeURIComponent(doi)}/retry`,
    { method: "POST" },
  );
}

/**
 * Batch retry multiple failed paper downloads.
 *
 * POST /api/papers/batch-retry
 */
export async function batchRetryDownloads(
  dois: string[],
): Promise<{ queued: number; dois: string[] }> {
  return request<{ queued: number; dois: string[] }>("/api/papers/batch-retry", {
    method: "POST",
    body: JSON.stringify({ dois }),
  });
}

/**
 * Analyze a downloaded paper — PDF to markdown + LLM relevance analysis.
 *
 * POST /api/papers/{doi}/analyze
 */
export async function analyzePaper(
  doi: string,
): Promise<{
  doi: string;
  title: string;
  markdown_length: number;
  research_topic: string;
  analysis: string;
}> {
  return request(`/api/papers/${encodeURIComponent(doi)}/analyze`, {
    method: "POST",
  });
}

// ---------------------------------------------------------------------------
// Subscription endpoints
// ---------------------------------------------------------------------------

/**
 * List all subscriptions.
 *
 * GET /api/subscriptions
 */
export async function listSubscriptions(): Promise<Subscription[]> {
  return request<Subscription[]>("/api/subscriptions");
}

/**
 * Create a new subscription.
 *
 * POST /api/subscriptions
 */
export async function createSubscription(
  data: CreateSubscriptionRequest,
): Promise<Subscription> {
  return request<Subscription>("/api/subscriptions", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

/**
 * Delete a subscription by ID.
 *
 * DELETE /api/subscriptions/{id}
 */
export async function deleteSubscription(
  id: string,
): Promise<DeleteSubscriptionResponse> {
  return request<DeleteSubscriptionResponse>(
    `/api/subscriptions/${encodeURIComponent(id)}`,
    { method: "DELETE" },
  );
}

// ---------------------------------------------------------------------------
// Cloudflare verification endpoints
// ---------------------------------------------------------------------------

export interface CfStatus {
  status: string;
  message: string;
  has_valid_session: boolean;
  expires_at: number | null;
}

/** Get current Cloudflare session status. */
export async function getCfStatus(): Promise<CfStatus> {
  return request<CfStatus>("/api/cf/status");
}

/** Trigger Cloudflare verification (opens browser). */
export async function triggerCfVerify(): Promise<CfStatus> {
  return request<CfStatus>("/api/cf/verify", { method: "POST" });
}

// ---------------------------------------------------------------------------
// Settings endpoints
// ---------------------------------------------------------------------------

export interface AppSettings {
  deepseek_api_key_masked: string;
  deepseek_api_key_set: boolean;
  deepseek_api_url: string;
  has_brain: boolean;
}

/** Get current application settings. */
export async function getSettings(): Promise<AppSettings> {
  return request<AppSettings>("/api/settings");
}

/** Update application settings. */
export async function updateSettings(data: {
  deepseek_api_key?: string;
  deepseek_api_url?: string;
}): Promise<{ ok: boolean; has_brain: boolean }> {
  return request("/api/settings", {
    method: "PUT",
    body: JSON.stringify(data),
  });
}
