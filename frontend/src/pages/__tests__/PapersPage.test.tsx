/**
 * Tests for the Papers page and its sub-components:
 * - PaperCard: displays paper data, Q-Score color, status, actions
 * - PaperFilters: search, filter, and sort controls
 * - PapersPage: integration of filters + paper list + approve/retry
 *
 * Requirements: 14.1, 14.2, 14.3, 14.4, 14.5, 4.5
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { PaperCard } from "../../components/PaperCard";
import { PaperFilters } from "../../components/PaperFilters";
import { PapersPage } from "../PapersPage";
import { PaperStatus, type ScoredPaper, type ListPapersParams } from "../../types";

// ---------------------------------------------------------------------------
// Mock API client
// ---------------------------------------------------------------------------

vi.mock("../../api/client", () => ({
  API_BASE_URL: "http://localhost:8000",
  WS_BASE_URL: "ws://localhost:8000",
  listPapers: vi.fn(),
  getPaperPdfUrl: vi.fn((doi: string) => `http://localhost:8000/api/papers/${encodeURIComponent(doi)}/pdf`),
  approvePapers: vi.fn(),
  retryDownload: vi.fn(),
}));

import { listPapers, approvePapers, retryDownload } from "../../api/client";

const mockListPapers = vi.mocked(listPapers);
const mockApprovePapers = vi.mocked(approvePapers);
const mockRetryDownload = vi.mocked(retryDownload);

// ---------------------------------------------------------------------------
// Test data helpers
// ---------------------------------------------------------------------------

function makePaper(overrides: Partial<ScoredPaper> & { doi?: string } = {}): ScoredPaper {
  const doi = overrides.doi ?? "10.1145/test-doi";
  return {
    metadata: {
      doi,
      title: "Test Paper Title",
      authors: ["Alice", "Bob"],
      year: 2024,
      venue: "CHI",
      source: "dblp",
      abstract: "An abstract about testing.",
      citation_count: 10,
      ...(overrides.metadata ?? {}),
    },
    qscore: {
      relevance: 80,
      citation_normalized: 60,
      recency: 100,
      venue: 100,
      total: 85,
      ...(overrides.qscore ?? {}),
    },
    status: overrides.status ?? PaperStatus.DOWNLOADED,
    relevance_reason: overrides.relevance_reason ?? "Highly relevant to HCI research",
    summary: overrides.summary ?? "本文研究了测试方法",
    topic_tag: overrides.topic_tag ?? "方法类",
    pdf_path: overrides.pdf_path ?? "papers/test.pdf",
    filename: overrides.filename ?? "test.pdf",
  };
}

// ---------------------------------------------------------------------------
// Setup / Teardown
// ---------------------------------------------------------------------------

beforeEach(() => {
  vi.clearAllMocks();
  mockListPapers.mockResolvedValue([]);
});

afterEach(() => {
  vi.restoreAllMocks();
});

// ---------------------------------------------------------------------------
// PaperCard tests
// ---------------------------------------------------------------------------

describe("PaperCard", () => {
  it("displays paper title, authors, venue, year", () => {
    const paper = makePaper();
    render(<PaperCard paper={paper} />);

    expect(screen.getByText("Test Paper Title")).toBeInTheDocument();
    expect(screen.getByText(/Alice, Bob/)).toBeInTheDocument();
    expect(screen.getByText(/CHI/)).toBeInTheDocument();
    expect(screen.getByText(/2024/)).toBeInTheDocument();
  });

  it("displays Q-Score with correct value", () => {
    const paper = makePaper({ qscore: { relevance: 80, citation_normalized: 60, recency: 100, venue: 100, total: 85 } });
    render(<PaperCard paper={paper} />);

    const badge = screen.getByTestId("qscore-badge");
    expect(badge).toHaveTextContent("Q: 85");
  });

  it("applies green color for Q-Score >= 60", () => {
    const paper = makePaper({ qscore: { relevance: 80, citation_normalized: 60, recency: 100, venue: 100, total: 75 } });
    render(<PaperCard paper={paper} />);

    const badge = screen.getByTestId("qscore-badge");
    expect(badge.className).toContain("bg-green-100");
  });

  it("applies yellow color for Q-Score 30-59", () => {
    const paper = makePaper({ qscore: { relevance: 40, citation_normalized: 30, recency: 40, venue: 50, total: 45 } });
    render(<PaperCard paper={paper} />);

    const badge = screen.getByTestId("qscore-badge");
    expect(badge.className).toContain("bg-yellow-100");
  });

  it("applies red color for Q-Score < 30", () => {
    const paper = makePaper({ qscore: { relevance: 10, citation_normalized: 10, recency: 10, venue: 10, total: 15 } });
    render(<PaperCard paper={paper} />);

    const badge = screen.getByTestId("qscore-badge");
    expect(badge.className).toContain("bg-red-100");
  });

  it("displays status badge", () => {
    const paper = makePaper({ status: PaperStatus.DOWNLOADED });
    render(<PaperCard paper={paper} />);

    const badge = screen.getByTestId("status-badge");
    expect(badge).toHaveTextContent("已下载");
  });

  it("displays summary and relevance reason", () => {
    const paper = makePaper({
      summary: "本文研究了测试方法",
      relevance_reason: "Highly relevant to HCI research",
    });
    render(<PaperCard paper={paper} />);

    expect(screen.getByText(/本文研究了测试方法/)).toBeInTheDocument();
    expect(screen.getByText(/Highly relevant to HCI research/)).toBeInTheDocument();
  });

  it("displays topic tag", () => {
    const paper = makePaper({ topic_tag: "方法类" });
    render(<PaperCard paper={paper} />);

    expect(screen.getByText("方法类")).toBeInTheDocument();
  });

  it("renders PDF preview link with correct URL", () => {
    const paper = makePaper({ doi: "10.1145/abc123" });
    render(<PaperCard paper={paper} />);

    const link = screen.getByTestId("pdf-preview-btn");
    expect(link).toHaveAttribute("href", "http://localhost:8000/api/papers/10.1145%2Fabc123/pdf");
    expect(link).toHaveAttribute("target", "_blank");
  });

  it("shows approve checkbox for PENDING_REVIEW papers", () => {
    const paper = makePaper({ status: PaperStatus.PENDING_REVIEW });
    const onToggle = vi.fn();
    render(<PaperCard paper={paper} selected={false} onToggleSelect={onToggle} />);

    const checkbox = screen.getByTestId("approve-checkbox");
    expect(checkbox).toBeInTheDocument();
    expect(checkbox).not.toBeChecked();

    fireEvent.click(checkbox);
    expect(onToggle).toHaveBeenCalledWith("10.1145/test-doi");
  });

  it("does not show approve checkbox for non-PENDING_REVIEW papers", () => {
    const paper = makePaper({ status: PaperStatus.DOWNLOADED });
    render(<PaperCard paper={paper} onToggleSelect={vi.fn()} />);

    expect(screen.queryByTestId("approve-checkbox")).not.toBeInTheDocument();
  });

  it("shows retry button for FAILED papers", () => {
    const paper = makePaper({ status: PaperStatus.FAILED });
    const onRetry = vi.fn();
    render(<PaperCard paper={paper} onRetry={onRetry} />);

    const btn = screen.getByTestId("retry-btn");
    expect(btn).toBeInTheDocument();

    fireEvent.click(btn);
    expect(onRetry).toHaveBeenCalledWith("10.1145/test-doi");
  });

  it("does not show retry button for non-FAILED papers", () => {
    const paper = makePaper({ status: PaperStatus.DOWNLOADED });
    render(<PaperCard paper={paper} onRetry={vi.fn()} />);

    expect(screen.queryByTestId("retry-btn")).not.toBeInTheDocument();
  });
});

// ---------------------------------------------------------------------------
// PaperFilters tests
// ---------------------------------------------------------------------------

describe("PaperFilters", () => {
  it("renders all filter controls", () => {
    const params: ListPapersParams = { sort_by: "qscore", sort_order: "desc" };
    render(<PaperFilters params={params} onChange={vi.fn()} />);

    expect(screen.getByTestId("search-input")).toBeInTheDocument();
    expect(screen.getByTestId("venue-input")).toBeInTheDocument();
    expect(screen.getByTestId("year-input")).toBeInTheDocument();
    expect(screen.getByTestId("min-qscore-input")).toBeInTheDocument();
    expect(screen.getByTestId("max-qscore-input")).toBeInTheDocument();
    expect(screen.getByTestId("topic-input")).toBeInTheDocument();
    expect(screen.getByTestId("sort-by-select")).toBeInTheDocument();
    expect(screen.getByTestId("sort-order-btn")).toBeInTheDocument();
  });

  it("calls onChange when venue filter changes", () => {
    const onChange = vi.fn();
    const params: ListPapersParams = { sort_by: "qscore", sort_order: "desc" };
    render(<PaperFilters params={params} onChange={onChange} />);

    fireEvent.change(screen.getByTestId("venue-input"), { target: { value: "CHI" } });
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ venue: "CHI" }));
  });

  it("calls onChange when year filter changes", () => {
    const onChange = vi.fn();
    const params: ListPapersParams = { sort_by: "qscore", sort_order: "desc" };
    render(<PaperFilters params={params} onChange={onChange} />);

    fireEvent.change(screen.getByTestId("year-input"), { target: { value: "2024" } });
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ year: 2024 }));
  });

  it("calls onChange when Q-Score range changes", () => {
    const onChange = vi.fn();
    const params: ListPapersParams = { sort_by: "qscore", sort_order: "desc" };
    render(<PaperFilters params={params} onChange={onChange} />);

    fireEvent.change(screen.getByTestId("min-qscore-input"), { target: { value: "30" } });
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ min_qscore: 30 }));

    fireEvent.change(screen.getByTestId("max-qscore-input"), { target: { value: "80" } });
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ max_qscore: 80 }));
  });

  it("calls onChange when topic tag changes", () => {
    const onChange = vi.fn();
    const params: ListPapersParams = { sort_by: "qscore", sort_order: "desc" };
    render(<PaperFilters params={params} onChange={onChange} />);

    fireEvent.change(screen.getByTestId("topic-input"), { target: { value: "方法类" } });
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ topic_tag: "方法类" }));
  });

  it("calls onChange when sort-by changes", () => {
    const onChange = vi.fn();
    const params: ListPapersParams = { sort_by: "qscore", sort_order: "desc" };
    render(<PaperFilters params={params} onChange={onChange} />);

    fireEvent.change(screen.getByTestId("sort-by-select"), { target: { value: "year" } });
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ sort_by: "year" }));
  });

  it("toggles sort order when button is clicked", () => {
    const onChange = vi.fn();
    const params: ListPapersParams = { sort_by: "qscore", sort_order: "desc" };
    render(<PaperFilters params={params} onChange={onChange} />);

    fireEvent.click(screen.getByTestId("sort-order-btn"));
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ sort_order: "asc" }));
  });

  it("debounces search input", async () => {
    const onChange = vi.fn();
    const params: ListPapersParams = { sort_by: "qscore", sort_order: "desc" };
    render(<PaperFilters params={params} onChange={onChange} />);

    fireEvent.change(screen.getByTestId("search-input"), { target: { value: "LLM" } });

    // Should not call immediately
    expect(onChange).not.toHaveBeenCalledWith(expect.objectContaining({ search: "LLM" }));

    // Wait for debounce
    await waitFor(() => {
      expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ search: "LLM" }));
    }, { timeout: 500 });
  });
});

// ---------------------------------------------------------------------------
// PapersPage integration tests
// ---------------------------------------------------------------------------

describe("PapersPage", () => {
  it("renders search and filter controls", async () => {
    mockListPapers.mockResolvedValue([]);
    render(<PapersPage />);

    expect(screen.getByText("论文浏览")).toBeInTheDocument();
    expect(screen.getByTestId("paper-filters")).toBeInTheDocument();
    expect(screen.getByTestId("search-input")).toBeInTheDocument();
  });

  it("displays paper cards with correct data", async () => {
    const papers = [
      makePaper({ doi: "10.1145/paper1", metadata: { doi: "10.1145/paper1", title: "Paper One", authors: ["Author A"], year: 2024, venue: "CHI", source: "dblp" } }),
      makePaper({ doi: "10.1145/paper2", metadata: { doi: "10.1145/paper2", title: "Paper Two", authors: ["Author B"], year: 2023, venue: "UIST", source: "dblp" } }),
    ];
    mockListPapers.mockResolvedValue(papers);

    render(<PapersPage />);

    await waitFor(() => {
      expect(screen.getByText("Paper One")).toBeInTheDocument();
    });

    expect(screen.getByText("Paper Two")).toBeInTheDocument();
    expect(screen.getByText(/Author A/)).toBeInTheDocument();
    expect(screen.getByText(/Author B/)).toBeInTheDocument();
  });

  it("calls listPapers with default sort params on mount", async () => {
    mockListPapers.mockResolvedValue([]);
    render(<PapersPage />);

    await waitFor(() => {
      expect(mockListPapers).toHaveBeenCalledWith(
        expect.objectContaining({ sort_by: "qscore", sort_order: "desc" })
      );
    });
  });

  it("calls listPapers with search param when search input changes", async () => {
    mockListPapers.mockResolvedValue([]);
    render(<PapersPage />);

    await waitFor(() => {
      expect(mockListPapers).toHaveBeenCalledTimes(1);
    });

    fireEvent.change(screen.getByTestId("search-input"), { target: { value: "HCI" } });

    await waitFor(() => {
      expect(mockListPapers).toHaveBeenCalledWith(
        expect.objectContaining({ search: "HCI" })
      );
    }, { timeout: 500 });
  });

  it("updates query params when filter controls change", async () => {
    mockListPapers.mockResolvedValue([]);
    render(<PapersPage />);

    await waitFor(() => {
      expect(mockListPapers).toHaveBeenCalledTimes(1);
    });

    fireEvent.change(screen.getByTestId("venue-input"), { target: { value: "CHI" } });

    await waitFor(() => {
      expect(mockListPapers).toHaveBeenCalledWith(
        expect.objectContaining({ venue: "CHI" })
      );
    });
  });

  it("sort controls trigger API call with updated sort params", async () => {
    mockListPapers.mockResolvedValue([]);
    render(<PapersPage />);

    await waitFor(() => {
      expect(mockListPapers).toHaveBeenCalledTimes(1);
    });

    fireEvent.change(screen.getByTestId("sort-by-select"), { target: { value: "year" } });

    await waitFor(() => {
      expect(mockListPapers).toHaveBeenCalledWith(
        expect.objectContaining({ sort_by: "year" })
      );
    });
  });

  it("shows PDF preview button with correct URL", async () => {
    const papers = [makePaper({ doi: "10.1145/pdf-test" })];
    mockListPapers.mockResolvedValue(papers);

    render(<PapersPage />);

    await waitFor(() => {
      expect(screen.getByTestId("pdf-preview-btn")).toBeInTheDocument();
    });

    const link = screen.getByTestId("pdf-preview-btn");
    expect(link).toHaveAttribute("href", expect.stringContaining("/api/papers/"));
  });

  it("shows approve checkbox for pending_review papers and handles approval", async () => {
    const papers = [
      makePaper({
        doi: "10.1145/pending1",
        metadata: { doi: "10.1145/pending1", title: "Pending Paper", authors: ["Author"], year: 2024, venue: "CHI", source: "dblp" },
        status: PaperStatus.PENDING_REVIEW,
      }),
    ];
    mockListPapers.mockResolvedValue(papers);
    mockApprovePapers.mockResolvedValue({ task_id: "current", approved_count: 1, dois: ["10.1145/pending1"] });

    render(<PapersPage />);

    await waitFor(() => {
      expect(screen.getByTestId("approve-checkbox")).toBeInTheDocument();
    });

    // Select the paper
    fireEvent.click(screen.getByTestId("approve-checkbox"));

    // Approve bar should appear
    await waitFor(() => {
      expect(screen.getByTestId("approve-btn")).toBeInTheDocument();
    });

    expect(screen.getByText(/已选择 1 篇论文/)).toBeInTheDocument();

    // Click approve
    fireEvent.click(screen.getByTestId("approve-btn"));

    await waitFor(() => {
      expect(mockApprovePapers).toHaveBeenCalledWith("current", ["10.1145/pending1"]);
    });
  });

  it("shows retry button for failed papers and handles retry", async () => {
    const papers = [
      makePaper({
        doi: "10.1145/failed1",
        metadata: { doi: "10.1145/failed1", title: "Failed Paper", authors: ["Author"], year: 2024, venue: "CHI", source: "dblp" },
        status: PaperStatus.FAILED,
      }),
    ];
    mockListPapers.mockResolvedValue(papers);
    mockRetryDownload.mockResolvedValue({ doi: "10.1145/failed1", status: "downloading" });

    render(<PapersPage />);

    await waitFor(() => {
      expect(screen.getByTestId("retry-btn")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("retry-btn"));

    await waitFor(() => {
      expect(mockRetryDownload).toHaveBeenCalledWith("10.1145/failed1");
    });
  });

  it("shows empty state when no papers match", async () => {
    mockListPapers.mockResolvedValue([]);
    render(<PapersPage />);

    await waitFor(() => {
      expect(screen.getByTestId("empty-state")).toBeInTheDocument();
    });

    expect(screen.getByText("暂无论文")).toBeInTheDocument();
  });

  it("shows error message when API call fails", async () => {
    mockListPapers.mockRejectedValue(new Error("Network error"));
    render(<PapersPage />);

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("Network error");
    });
  });
});
