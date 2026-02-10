/**
 * Tests for the Subscriptions page and its sub-components:
 * - SubscriptionList: displays subscriptions, handles delete with confirmation
 * - SubscriptionForm: renders form, validates, submits via API
 * - FailedPapersList: displays failed papers, retry button works
 * - SubscriptionsPage: integration of all three components
 *
 * Requirements: 15.1, 15.2, 15.3, 15.4, 15.5
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { SubscriptionList } from "../../components/SubscriptionList";
import { SubscriptionForm } from "../../components/SubscriptionForm";
import { FailedPapersList } from "../../components/FailedPapersList";
import { SubscriptionsPage } from "../SubscriptionsPage";
import { PaperStatus, type Subscription, type ScoredPaper } from "../../types";

// ---------------------------------------------------------------------------
// Mock API client
// ---------------------------------------------------------------------------

vi.mock("../../api/client", () => ({
  API_BASE_URL: "http://localhost:8000",
  WS_BASE_URL: "ws://localhost:8000",
  listSubscriptions: vi.fn(),
  createSubscription: vi.fn(),
  deleteSubscription: vi.fn(),
  listPapers: vi.fn(),
  retryDownload: vi.fn(),
}));

import {
  listSubscriptions,
  createSubscription,
  deleteSubscription,
  listPapers,
  retryDownload,
} from "../../api/client";

const mockListSubscriptions = vi.mocked(listSubscriptions);
const mockCreateSubscription = vi.mocked(createSubscription);
const mockDeleteSubscription = vi.mocked(deleteSubscription);
const mockListPapers = vi.mocked(listPapers);
const mockRetryDownload = vi.mocked(retryDownload);

// ---------------------------------------------------------------------------
// Test data helpers
// ---------------------------------------------------------------------------

function makeSubscription(overrides: Partial<Subscription> = {}): Subscription {
  return {
    id: "sub-1",
    venue_key: "conf/chi/chi2024",
    issn: null,
    keywords: ["LLM", "HCI"],
    research_topic: "test topic",
    cron_expression: null,
    interval_hours: 24,
    last_updated: "2024-06-15T10:30:00Z",
    paper_count: 42,
    ...overrides,
  };
}

function makeFailedPaper(overrides: Partial<ScoredPaper> & { doi?: string } = {}): ScoredPaper {
  const doi = overrides.doi ?? "10.1145/failed-doi";
  return {
    metadata: {
      doi,
      title: "Failed Paper Title",
      authors: ["Alice"],
      year: 2024,
      venue: "CHI",
      source: "dblp",
      abstract: null,
      citation_count: null,
      ...(overrides.metadata ?? {}),
    },
    qscore: {
      relevance: 0,
      citation_normalized: 0,
      recency: 0,
      venue: 0,
      total: 0,
      ...(overrides.qscore ?? {}),
    },
    status: overrides.status ?? PaperStatus.FAILED,
    relevance_reason: overrides.relevance_reason ?? "HTTP 403 after 3 retries",
    summary: null,
    topic_tag: null,
    pdf_path: null,
    filename: null,
  };
}

// ---------------------------------------------------------------------------
// Setup / Teardown
// ---------------------------------------------------------------------------

beforeEach(() => {
  vi.clearAllMocks();
  mockListSubscriptions.mockResolvedValue([]);
  mockListPapers.mockResolvedValue([]);
});

afterEach(() => {
  vi.restoreAllMocks();
});

// ---------------------------------------------------------------------------
// SubscriptionList tests
// ---------------------------------------------------------------------------

describe("SubscriptionList", () => {
  it("shows loading state initially", () => {
    mockListSubscriptions.mockReturnValue(new Promise(() => {}));
    render(<SubscriptionList />);
    expect(screen.getByText("加载中...")).toBeInTheDocument();
  });

  it("displays subscriptions after loading", async () => {
    const subs: Subscription[] = [
      makeSubscription({ id: "sub-1", venue_key: "conf/chi/chi2024", paper_count: 42 }),
      makeSubscription({ id: "sub-2", venue_key: null, issn: "1234-5678", keywords: [], paper_count: 10, last_updated: null }),
    ];
    mockListSubscriptions.mockResolvedValue(subs);

    render(<SubscriptionList />);

    await waitFor(() => {
      expect(screen.getByText("conf/chi/chi2024")).toBeInTheDocument();
    });

    expect(screen.getByText("1234-5678")).toBeInTheDocument();
    expect(screen.getByText("LLM, HCI")).toBeInTheDocument();
    expect(screen.getByText("42")).toBeInTheDocument();
    expect(screen.getByText("10")).toBeInTheDocument();
    expect(screen.getByText("从未更新")).toBeInTheDocument();
  });

  it("shows empty state when no subscriptions exist", async () => {
    mockListSubscriptions.mockResolvedValue([]);
    render(<SubscriptionList />);

    await waitFor(() => {
      expect(screen.getByTestId("empty-state")).toBeInTheDocument();
    });
    expect(screen.getByText("暂无订阅")).toBeInTheDocument();
  });

  it("shows error when API call fails", async () => {
    mockListSubscriptions.mockRejectedValue(new Error("Network error"));
    render(<SubscriptionList />);

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("Network error");
    });
  });

  it("shows confirmation dialog before deleting", async () => {
    const subs = [makeSubscription({ id: "sub-del" })];
    mockListSubscriptions.mockResolvedValue(subs);

    render(<SubscriptionList />);

    await waitFor(() => {
      expect(screen.getByTestId("delete-btn-sub-del")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("delete-btn-sub-del"));

    expect(screen.getByTestId("confirm-dialog")).toBeInTheDocument();
    expect(screen.getByText(/确定要删除此订阅吗/)).toBeInTheDocument();
  });

  it("deletes subscription after confirmation", async () => {
    const subs = [makeSubscription({ id: "sub-del" })];
    mockListSubscriptions.mockResolvedValue(subs);
    mockDeleteSubscription.mockResolvedValue({ id: "sub-del", deleted: true });

    render(<SubscriptionList />);

    await waitFor(() => {
      expect(screen.getByTestId("delete-btn-sub-del")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("delete-btn-sub-del"));
    fireEvent.click(screen.getByTestId("confirm-delete-btn"));

    await waitFor(() => {
      expect(mockDeleteSubscription).toHaveBeenCalledWith("sub-del");
    });

    // Subscription should be removed from the list
    await waitFor(() => {
      expect(screen.getByText("暂无订阅")).toBeInTheDocument();
    });
  });

  it("cancels delete when cancel button is clicked", async () => {
    const subs = [makeSubscription({ id: "sub-cancel" })];
    mockListSubscriptions.mockResolvedValue(subs);

    render(<SubscriptionList />);

    await waitFor(() => {
      expect(screen.getByTestId("delete-btn-sub-cancel")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("delete-btn-sub-cancel"));
    expect(screen.getByTestId("confirm-dialog")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("cancel-delete-btn"));
    expect(screen.queryByTestId("confirm-dialog")).not.toBeInTheDocument();
    expect(mockDeleteSubscription).not.toHaveBeenCalled();
  });

  it("refreshes when refreshTrigger changes", async () => {
    mockListSubscriptions.mockResolvedValue([]);

    const { rerender } = render(<SubscriptionList refreshTrigger={0} />);

    await waitFor(() => {
      expect(mockListSubscriptions).toHaveBeenCalledTimes(1);
    });

    rerender(<SubscriptionList refreshTrigger={1} />);

    await waitFor(() => {
      expect(mockListSubscriptions).toHaveBeenCalledTimes(2);
    });
  });
});

// ---------------------------------------------------------------------------
// SubscriptionForm tests
// ---------------------------------------------------------------------------

describe("SubscriptionForm", () => {
  it("renders the form with all required fields", () => {
    render(<SubscriptionForm />);

    expect(screen.getByTestId("subscription-form")).toBeInTheDocument();
    expect(screen.getByText("会议 (Conference)")).toBeInTheDocument();
    expect(screen.getByText("期刊 (Journal)")).toBeInTheDocument();
    expect(screen.getByLabelText("会议 Key")).toBeInTheDocument();
    expect(screen.getByLabelText("关键词（逗号分隔）")).toBeInTheDocument();
    expect(screen.getByLabelText("研究方向描述")).toBeInTheDocument();
    expect(screen.getByLabelText("更新间隔（小时）")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "添加订阅" })).toBeInTheDocument();
  });

  it("switches between conference and journal input", () => {
    render(<SubscriptionForm />);

    // Default: conference input visible
    expect(screen.getByLabelText("会议 Key")).toBeInTheDocument();

    // Switch to journal
    fireEvent.click(screen.getByText("期刊 (Journal)"));
    expect(screen.getByLabelText("期刊 ISSN")).toBeInTheDocument();

    // Switch back to conference
    fireEvent.click(screen.getByText("会议 (Conference)"));
    expect(screen.getByLabelText("会议 Key")).toBeInTheDocument();
  });

  it("shows validation error when venue key is empty", async () => {
    render(<SubscriptionForm />);

    fireEvent.click(screen.getByRole("button", { name: "添加订阅" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(
        "请输入会议 Key（如 conf/chi/chi2024）"
      );
    });

    expect(mockCreateSubscription).not.toHaveBeenCalled();
  });

  it("shows validation error when ISSN is empty", async () => {
    render(<SubscriptionForm />);

    fireEvent.click(screen.getByText("期刊 (Journal)"));
    fireEvent.click(screen.getByRole("button", { name: "添加订阅" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("请输入期刊 ISSN");
    });

    expect(mockCreateSubscription).not.toHaveBeenCalled();
  });

  it("submits a conference subscription via API and shows success", async () => {
    mockCreateSubscription.mockResolvedValue(
      makeSubscription({ id: "new-sub" })
    );

    render(<SubscriptionForm />);

    fireEvent.change(screen.getByLabelText("会议 Key"), {
      target: { value: "conf/chi/chi2024" },
    });
    fireEvent.change(screen.getByLabelText("关键词（逗号分隔）"), {
      target: { value: "LLM, HCI" },
    });
    fireEvent.change(screen.getByLabelText("研究方向描述"), {
      target: { value: "大语言模型在人机交互中的应用" },
    });
    fireEvent.change(screen.getByLabelText("更新间隔（小时）"), {
      target: { value: "24" },
    });

    fireEvent.click(screen.getByRole("button", { name: "添加订阅" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("订阅已创建！");
    });

    expect(mockCreateSubscription).toHaveBeenCalledWith({
      venue_key: "conf/chi/chi2024",
      keywords: ["LLM", "HCI"],
      research_topic: "大语言模型在人机交互中的应用",
      interval_hours: 24,
    });
  });

  it("submits a journal subscription via API", async () => {
    mockCreateSubscription.mockResolvedValue(
      makeSubscription({ id: "j-sub", issn: "1234-5678", venue_key: null })
    );

    render(<SubscriptionForm />);

    fireEvent.click(screen.getByText("期刊 (Journal)"));
    fireEvent.change(screen.getByLabelText("期刊 ISSN"), {
      target: { value: "1234-5678" },
    });

    fireEvent.click(screen.getByRole("button", { name: "添加订阅" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("订阅已创建！");
    });

    expect(mockCreateSubscription).toHaveBeenCalledWith({
      issn: "1234-5678",
      keywords: undefined,
      research_topic: undefined,
      interval_hours: undefined,
    });
  });

  it("shows error message when API call fails", async () => {
    mockCreateSubscription.mockRejectedValue(
      new Error("HTTP 500: Internal Server Error")
    );

    render(<SubscriptionForm />);

    fireEvent.change(screen.getByLabelText("会议 Key"), {
      target: { value: "conf/chi/chi2024" },
    });
    fireEvent.click(screen.getByRole("button", { name: "添加订阅" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(
        "HTTP 500: Internal Server Error"
      );
    });
  });

  it("calls onSubscriptionCreated callback after successful creation", async () => {
    mockCreateSubscription.mockResolvedValue(makeSubscription());
    const onCreated = vi.fn();

    render(<SubscriptionForm onSubscriptionCreated={onCreated} />);

    fireEvent.change(screen.getByLabelText("会议 Key"), {
      target: { value: "conf/chi/chi2024" },
    });
    fireEvent.click(screen.getByRole("button", { name: "添加订阅" }));

    await waitFor(() => {
      expect(onCreated).toHaveBeenCalled();
    });
  });
});

// ---------------------------------------------------------------------------
// FailedPapersList tests
// ---------------------------------------------------------------------------

describe("FailedPapersList", () => {
  it("shows loading state initially", () => {
    mockListPapers.mockReturnValue(new Promise(() => {}));
    render(<FailedPapersList />);
    expect(screen.getByText("加载中...")).toBeInTheDocument();
  });

  it("displays failed papers after loading", async () => {
    const papers: ScoredPaper[] = [
      makeFailedPaper({
        doi: "10.1145/fail1",
        metadata: { doi: "10.1145/fail1", title: "Failed Paper One", authors: ["Alice"], year: 2024, venue: "CHI", source: "dblp" },
        status: PaperStatus.FAILED,
        relevance_reason: "HTTP 403 after 3 retries",
      }),
      makeFailedPaper({
        doi: "10.1145/paywall1",
        metadata: { doi: "10.1145/paywall1", title: "Paywall Paper", authors: ["Bob"], year: 2023, venue: "UIST", source: "dblp" },
        status: PaperStatus.PAYWALL_LOCKED,
        relevance_reason: "No OA link available",
      }),
    ];
    mockListPapers.mockResolvedValue(papers);

    render(<FailedPapersList />);

    await waitFor(() => {
      expect(screen.getByText("Failed Paper One")).toBeInTheDocument();
    });

    expect(screen.getByText("Paywall Paper")).toBeInTheDocument();
    expect(screen.getByText("DOI: 10.1145/fail1")).toBeInTheDocument();
    expect(screen.getByText("DOI: 10.1145/paywall1")).toBeInTheDocument();
    expect(screen.getByText("下载失败")).toBeInTheDocument();
    expect(screen.getByText("付费墙锁定")).toBeInTheDocument();
  });

  it("filters out non-failed papers", async () => {
    const papers: ScoredPaper[] = [
      makeFailedPaper({
        doi: "10.1145/fail1",
        status: PaperStatus.FAILED,
      }),
      makeFailedPaper({
        doi: "10.1145/ok1",
        metadata: { doi: "10.1145/ok1", title: "OK Paper", authors: ["Charlie"], year: 2024, venue: "CHI", source: "dblp" },
        status: PaperStatus.DOWNLOADED,
      }),
    ];
    mockListPapers.mockResolvedValue(papers);

    render(<FailedPapersList />);

    await waitFor(() => {
      expect(screen.getByText("Failed Paper Title")).toBeInTheDocument();
    });

    expect(screen.queryByText("OK Paper")).not.toBeInTheDocument();
  });

  it("shows empty state when no failed papers exist", async () => {
    mockListPapers.mockResolvedValue([]);
    render(<FailedPapersList />);

    await waitFor(() => {
      expect(screen.getByTestId("empty-state")).toBeInTheDocument();
    });
    expect(screen.getByText("暂无失败论文")).toBeInTheDocument();
  });

  it("shows error when API call fails", async () => {
    mockListPapers.mockRejectedValue(new Error("Network error"));
    render(<FailedPapersList />);

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("Network error");
    });
  });

  it("handles retry button click", async () => {
    const papers = [
      makeFailedPaper({ doi: "10.1145/retry1", status: PaperStatus.FAILED }),
    ];
    mockListPapers.mockResolvedValue(papers);
    mockRetryDownload.mockResolvedValue({ doi: "10.1145/retry1", status: "downloading" });

    render(<FailedPapersList />);

    await waitFor(() => {
      expect(screen.getByTestId("retry-btn-10.1145/retry1")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("retry-btn-10.1145/retry1"));

    await waitFor(() => {
      expect(mockRetryDownload).toHaveBeenCalledWith("10.1145/retry1");
    });

    // Paper should be removed from the list after retry
    await waitFor(() => {
      expect(screen.getByText("暂无失败论文")).toBeInTheDocument();
    });
  });

  it("shows error when retry fails", async () => {
    const papers = [
      makeFailedPaper({ doi: "10.1145/retry-fail", status: PaperStatus.FAILED }),
    ];
    mockListPapers.mockResolvedValue(papers);
    mockRetryDownload.mockRejectedValue(new Error("Retry failed"));

    render(<FailedPapersList />);

    await waitFor(() => {
      expect(screen.getByTestId("retry-btn-10.1145/retry-fail")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("retry-btn-10.1145/retry-fail"));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("Retry failed");
    });
  });

  it("refreshes when refreshTrigger changes", async () => {
    mockListPapers.mockResolvedValue([]);

    const { rerender } = render(<FailedPapersList refreshTrigger={0} />);

    await waitFor(() => {
      expect(mockListPapers).toHaveBeenCalledTimes(1);
    });

    rerender(<FailedPapersList refreshTrigger={1} />);

    await waitFor(() => {
      expect(mockListPapers).toHaveBeenCalledTimes(2);
    });
  });
});

// ---------------------------------------------------------------------------
// SubscriptionsPage integration tests
// ---------------------------------------------------------------------------

describe("SubscriptionsPage", () => {
  it("renders all three sub-components", async () => {
    mockListSubscriptions.mockResolvedValue([]);
    mockListPapers.mockResolvedValue([]);

    render(<SubscriptionsPage />);

    expect(screen.getByText("订阅管理")).toBeInTheDocument();
    expect(screen.getByTestId("subscription-form")).toBeInTheDocument();
    expect(screen.getByText("订阅列表")).toBeInTheDocument();
    expect(screen.getByText("失败论文")).toBeInTheDocument();
  });

  it("refreshes subscription list after form submission", async () => {
    mockListSubscriptions.mockResolvedValue([]);
    mockListPapers.mockResolvedValue([]);
    mockCreateSubscription.mockResolvedValue(makeSubscription({ id: "new-sub" }));

    render(<SubscriptionsPage />);

    // Wait for initial load
    await waitFor(() => {
      expect(mockListSubscriptions).toHaveBeenCalledTimes(1);
    });

    // Fill and submit form
    fireEvent.change(screen.getByLabelText("会议 Key"), {
      target: { value: "conf/uist/uist2024" },
    });
    fireEvent.click(screen.getByRole("button", { name: "添加订阅" }));

    // Wait for subscription creation and list refresh
    await waitFor(() => {
      expect(mockCreateSubscription).toHaveBeenCalled();
    });

    await waitFor(() => {
      expect(mockListSubscriptions).toHaveBeenCalledTimes(2);
    });
  });
});
