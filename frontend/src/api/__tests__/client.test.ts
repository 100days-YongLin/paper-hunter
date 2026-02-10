/**
 * API client tests with mocked fetch.
 *
 * Validates that each API function sends the correct HTTP method, URL,
 * headers, and body, and correctly parses responses.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  API_BASE_URL,
  createTask,
  listTasks,
  getTask,
  approvePapers,
  listPapers,
  getPaperPdfUrl,
  retryDownload,
  listSubscriptions,
  createSubscription,
  deleteSubscription,
} from "../client";
import { PaperStatus } from "../../types";

// ---------------------------------------------------------------------------
// Mock fetch
// ---------------------------------------------------------------------------

function mockFetchResponse(body: unknown, status = 200) {
  return vi.fn().mockResolvedValue({
    ok: status >= 200 && status < 300,
    status,
    text: () => Promise.resolve(JSON.stringify(body)),
  });
}

let originalFetch: typeof globalThis.fetch;

beforeEach(() => {
  originalFetch = globalThis.fetch;
});

afterEach(() => {
  globalThis.fetch = originalFetch;
  vi.restoreAllMocks();
});

// ---------------------------------------------------------------------------
// Task endpoints
// ---------------------------------------------------------------------------

describe("createTask", () => {
  it("should POST to /api/tasks with the request body", async () => {
    const mockResponse = { id: "task-1", status: "pending" };
    globalThis.fetch = mockFetchResponse(mockResponse, 201);

    const result = await createTask({ venue_key: "conf/chi/chi2024" });

    expect(result).toEqual(mockResponse);
    expect(globalThis.fetch).toHaveBeenCalledWith(
      `${API_BASE_URL}/api/tasks`,
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ venue_key: "conf/chi/chi2024" }),
      }),
    );
  });
});

describe("listTasks", () => {
  it("should GET /api/tasks", async () => {
    const mockTasks = [
      { id: "t1", status: "completed", keywords: [], created_at: "2024-01-01T00:00:00Z" },
    ];
    globalThis.fetch = mockFetchResponse(mockTasks);

    const result = await listTasks();

    expect(result).toEqual(mockTasks);
    expect(globalThis.fetch).toHaveBeenCalledWith(
      `${API_BASE_URL}/api/tasks`,
      expect.objectContaining({ headers: expect.any(Object) }),
    );
  });
});

describe("getTask", () => {
  it("should GET /api/tasks/{id}", async () => {
    const mockTask = { id: "t1", status: "running" };
    globalThis.fetch = mockFetchResponse(mockTask);

    const result = await getTask("t1");

    expect(result).toEqual(mockTask);
    expect(globalThis.fetch).toHaveBeenCalledWith(
      `${API_BASE_URL}/api/tasks/t1`,
      expect.any(Object),
    );
  });
});

describe("approvePapers", () => {
  it("should POST to /api/tasks/{id}/approve with DOI list", async () => {
    const mockResponse = { task_id: "t1", approved_count: 2, dois: ["doi1", "doi2"] };
    globalThis.fetch = mockFetchResponse(mockResponse);

    const result = await approvePapers("t1", ["doi1", "doi2"]);

    expect(result).toEqual(mockResponse);
    expect(globalThis.fetch).toHaveBeenCalledWith(
      `${API_BASE_URL}/api/tasks/t1/approve`,
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ dois: ["doi1", "doi2"] }),
      }),
    );
  });
});

// ---------------------------------------------------------------------------
// Paper endpoints
// ---------------------------------------------------------------------------

describe("listPapers", () => {
  it("should GET /api/papers without params", async () => {
    const mockPapers = [
      {
        metadata: { doi: "10.1145/1", title: "Test", authors: [], year: 2024, venue: "CHI", source: "dblp" },
        qscore: { relevance: 80, citation_normalized: 50, recency: 100, venue: 100, total: 80 },
        status: PaperStatus.DOWNLOADED,
      },
    ];
    globalThis.fetch = mockFetchResponse(mockPapers);

    const result = await listPapers();

    expect(result).toEqual(mockPapers);
    expect(globalThis.fetch).toHaveBeenCalledWith(
      `${API_BASE_URL}/api/papers`,
      expect.any(Object),
    );
  });

  it("should append query parameters when provided", async () => {
    globalThis.fetch = mockFetchResponse([]);

    await listPapers({ search: "LLM", venue: "CHI", sort_by: "qscore" });

    const calledUrl = (globalThis.fetch as ReturnType<typeof vi.fn>).mock.calls[0][0] as string;
    expect(calledUrl).toContain("search=LLM");
    expect(calledUrl).toContain("venue=CHI");
    expect(calledUrl).toContain("sort_by=qscore");
  });
});

describe("getPaperPdfUrl", () => {
  it("should return the correct URL for a DOI", () => {
    const url = getPaperPdfUrl("10.1145/12345");
    expect(url).toBe(`${API_BASE_URL}/api/papers/${encodeURIComponent("10.1145/12345")}/pdf`);
  });
});

describe("retryDownload", () => {
  it("should POST to /api/papers/{doi}/retry", async () => {
    const mockResponse = { doi: "10.1145/1", status: "retry_queued" };
    globalThis.fetch = mockFetchResponse(mockResponse);

    const result = await retryDownload("10.1145/1");

    expect(result).toEqual(mockResponse);
    expect(globalThis.fetch).toHaveBeenCalledWith(
      `${API_BASE_URL}/api/papers/${encodeURIComponent("10.1145/1")}/retry`,
      expect.objectContaining({ method: "POST" }),
    );
  });
});

// ---------------------------------------------------------------------------
// Subscription endpoints
// ---------------------------------------------------------------------------

describe("listSubscriptions", () => {
  it("should GET /api/subscriptions", async () => {
    const mockSubs = [{ id: "sub-1", paper_count: 10, keywords: [] }];
    globalThis.fetch = mockFetchResponse(mockSubs);

    const result = await listSubscriptions();

    expect(result).toEqual(mockSubs);
  });
});

describe("createSubscription", () => {
  it("should POST to /api/subscriptions", async () => {
    const mockSub = { id: "sub-new", venue_key: "conf/chi/chi2024", paper_count: 0, keywords: [] };
    globalThis.fetch = mockFetchResponse(mockSub, 201);

    const result = await createSubscription({ venue_key: "conf/chi/chi2024" });

    expect(result).toEqual(mockSub);
    expect(globalThis.fetch).toHaveBeenCalledWith(
      `${API_BASE_URL}/api/subscriptions`,
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ venue_key: "conf/chi/chi2024" }),
      }),
    );
  });
});

describe("deleteSubscription", () => {
  it("should DELETE /api/subscriptions/{id}", async () => {
    const mockResponse = { id: "sub-1", deleted: true };
    globalThis.fetch = mockFetchResponse(mockResponse);

    const result = await deleteSubscription("sub-1");

    expect(result).toEqual(mockResponse);
    expect(globalThis.fetch).toHaveBeenCalledWith(
      `${API_BASE_URL}/api/subscriptions/sub-1`,
      expect.objectContaining({ method: "DELETE" }),
    );
  });
});

// ---------------------------------------------------------------------------
// Error handling
// ---------------------------------------------------------------------------

describe("error handling", () => {
  it("should throw on non-OK response", async () => {
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: false,
      status: 404,
      text: () => Promise.resolve('{"detail":"Not found"}'),
    });

    await expect(listTasks()).rejects.toThrow("HTTP 404");
  });
});
