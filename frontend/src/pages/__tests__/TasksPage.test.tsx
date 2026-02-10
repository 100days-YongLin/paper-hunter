/**
 * Tests for the Tasks page and its sub-components:
 * - TaskForm: renders correctly, submits data via API
 * - TaskList: displays tasks fetched from API
 * - TaskProgress: shows real-time progress data
 *
 * Requirements: 13.1, 13.2, 13.3, 13.4
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { TaskForm } from "../../components/TaskForm";
import { TaskList } from "../../components/TaskList";
import { TaskProgress } from "../../components/TaskProgress";
import { TasksPage } from "../TasksPage";
import type { FetchTask, TaskProgress as TaskProgressData } from "../../types";

// ---------------------------------------------------------------------------
// Mock API client
// ---------------------------------------------------------------------------

vi.mock("../../api/client", () => ({
  API_BASE_URL: "http://localhost:8000",
  WS_BASE_URL: "ws://localhost:8000",
  createTask: vi.fn(),
  listTasks: vi.fn(),
}));

// Mock the WebSocket hook so tests don't try to open real connections
vi.mock("../../hooks/useWebSocket", () => ({
  useWebSocket: vi.fn(() => ({
    progress: null,
    status: "disconnected",
    reconnect: vi.fn(),
  })),
}));

import { createTask, listTasks } from "../../api/client";
import { useWebSocket } from "../../hooks/useWebSocket";

const mockCreateTask = vi.mocked(createTask);
const mockListTasks = vi.mocked(listTasks);
const mockUseWebSocket = vi.mocked(useWebSocket);

// ---------------------------------------------------------------------------
// Setup / Teardown
// ---------------------------------------------------------------------------

beforeEach(() => {
  vi.clearAllMocks();
  mockListTasks.mockResolvedValue([]);
  mockUseWebSocket.mockReturnValue({
    progress: null,
    status: "disconnected",
    reconnect: vi.fn(),
  });
});

afterEach(() => {
  vi.restoreAllMocks();
});

// ---------------------------------------------------------------------------
// TaskForm tests
// ---------------------------------------------------------------------------

describe("TaskForm", () => {
  it("renders the form with all required fields", () => {
    render(<TaskForm />);

    expect(screen.getByText("提交抓取任务")).toBeInTheDocument();
    expect(screen.getByText("会议 (Conference)")).toBeInTheDocument();
    expect(screen.getByText("期刊 (Journal)")).toBeInTheDocument();
    expect(screen.getByLabelText("会议 Key")).toBeInTheDocument();
    expect(screen.getByLabelText("关键词（逗号分隔）")).toBeInTheDocument();
    expect(screen.getByLabelText("研究方向描述")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "提交任务" })).toBeInTheDocument();
  });

  it("switches between conference and journal input", () => {
    render(<TaskForm />);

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
    render(<TaskForm />);

    fireEvent.click(screen.getByRole("button", { name: "提交任务" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(
        "请输入会议 Key（如 conf/chi/chi2024）"
      );
    });

    expect(mockCreateTask).not.toHaveBeenCalled();
  });

  it("shows validation error when ISSN is empty", async () => {
    render(<TaskForm />);

    fireEvent.click(screen.getByText("期刊 (Journal)"));
    fireEvent.click(screen.getByRole("button", { name: "提交任务" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("请输入期刊 ISSN");
    });

    expect(mockCreateTask).not.toHaveBeenCalled();
  });

  it("submits a conference task via API and shows success", async () => {
    mockCreateTask.mockResolvedValue({ id: "task-abc123", status: "pending" });

    render(<TaskForm />);

    fireEvent.change(screen.getByLabelText("会议 Key"), {
      target: { value: "conf/chi/chi2024" },
    });
    fireEvent.change(screen.getByLabelText("关键词（逗号分隔）"), {
      target: { value: "LLM, HCI" },
    });
    fireEvent.change(screen.getByLabelText("研究方向描述"), {
      target: { value: "大语言模型在人机交互中的应用" },
    });

    fireEvent.click(screen.getByRole("button", { name: "提交任务" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("任务已创建！ID: task-abc123");
    });

    expect(mockCreateTask).toHaveBeenCalledWith({
      venue_key: "conf/chi/chi2024",
      keywords: ["LLM", "HCI"],
      research_topic: "大语言模型在人机交互中的应用",
    });
  });

  it("submits a journal task via API", async () => {
    mockCreateTask.mockResolvedValue({ id: "task-j1", status: "pending" });

    render(<TaskForm />);

    fireEvent.click(screen.getByText("期刊 (Journal)"));
    fireEvent.change(screen.getByLabelText("期刊 ISSN"), {
      target: { value: "1234-5678" },
    });

    fireEvent.click(screen.getByRole("button", { name: "提交任务" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("任务已创建！ID: task-j1");
    });

    expect(mockCreateTask).toHaveBeenCalledWith({
      issn: "1234-5678",
      keywords: undefined,
      research_topic: undefined,
    });
  });

  it("shows error message when API call fails", async () => {
    mockCreateTask.mockRejectedValue(new Error("HTTP 500: Internal Server Error"));

    render(<TaskForm />);

    fireEvent.change(screen.getByLabelText("会议 Key"), {
      target: { value: "conf/chi/chi2024" },
    });
    fireEvent.click(screen.getByRole("button", { name: "提交任务" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("HTTP 500: Internal Server Error");
    });
  });
});

// ---------------------------------------------------------------------------
// TaskList tests
// ---------------------------------------------------------------------------

describe("TaskList", () => {
  it("shows loading state initially", () => {
    // Make listTasks hang so we can see loading state
    mockListTasks.mockReturnValue(new Promise(() => {}));

    render(<TaskList />);

    expect(screen.getByText("加载中...")).toBeInTheDocument();
  });

  it("displays tasks after loading", async () => {
    const mockTasks: FetchTask[] = [
      {
        id: "task-abcdef12",
        venue_key: "conf/chi/chi2024",
        issn: null,
        keywords: ["LLM", "HCI"],
        research_topic: "test topic",
        weights: { relevance: 0.35, citation: 0.25, recency: 0.15, venue: 0.25 },
        created_at: "2024-06-15T10:30:00Z",
        status: "completed",
      },
      {
        id: "task-xyz98765",
        venue_key: null,
        issn: "1234-5678",
        keywords: [],
        research_topic: null,
        weights: { relevance: 0.35, citation: 0.25, recency: 0.15, venue: 0.25 },
        created_at: "2024-06-16T08:00:00Z",
        status: "running",
      },
    ];
    mockListTasks.mockResolvedValue(mockTasks);

    render(<TaskList />);

    await waitFor(() => {
      expect(screen.getByText("task-abc...")).toBeInTheDocument();
    });

    expect(screen.getByText("conf/chi/chi2024")).toBeInTheDocument();
    expect(screen.getByText("LLM, HCI")).toBeInTheDocument();
    expect(screen.getByText("已完成")).toBeInTheDocument();
    expect(screen.getByText("1234-5678")).toBeInTheDocument();
    expect(screen.getByText("运行中")).toBeInTheDocument();
  });

  it("shows empty state when no tasks exist", async () => {
    mockListTasks.mockResolvedValue([]);

    render(<TaskList />);

    await waitFor(() => {
      expect(screen.getByText("暂无任务")).toBeInTheDocument();
    });
  });

  it("shows error when API call fails", async () => {
    mockListTasks.mockRejectedValue(new Error("Network error"));

    render(<TaskList />);

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("Network error");
    });
  });

  it("refreshes when refreshTrigger changes", async () => {
    mockListTasks.mockResolvedValue([]);

    const { rerender } = render(<TaskList refreshTrigger={0} />);

    await waitFor(() => {
      expect(mockListTasks).toHaveBeenCalledTimes(1);
    });

    rerender(<TaskList refreshTrigger={1} />);

    await waitFor(() => {
      expect(mockListTasks).toHaveBeenCalledTimes(2);
    });
  });
});

// ---------------------------------------------------------------------------
// TaskProgress tests
// ---------------------------------------------------------------------------

describe("TaskProgress", () => {
  it("shows waiting message when no progress data", () => {
    render(<TaskProgress />);

    expect(screen.getByText("实时进度")).toBeInTheDocument();
    expect(screen.getByText("等待任务进度数据...")).toBeInTheDocument();
  });

  it("shows progress data from WebSocket", () => {
    const progressData: TaskProgressData = {
      task_id: "task-ws-1",
      discovered: 50,
      downloading: 10,
      completed: 35,
      failed: 5,
      total: 100,
    };

    mockUseWebSocket.mockReturnValue({
      progress: progressData,
      status: "connected",
      reconnect: vi.fn(),
    });

    render(<TaskProgress />);

    expect(screen.getByText("task-ws-1")).toBeInTheDocument();
    // Check summary stats
    expect(screen.getByText("50")).toBeInTheDocument();
    expect(screen.getByText("10")).toBeInTheDocument();
    expect(screen.getByText("35")).toBeInTheDocument();
    expect(screen.getByText("5")).toBeInTheDocument();
    // Check progress bar labels
    expect(screen.getByText("已连接")).toBeInTheDocument();
  });

  it("uses external progress data when provided", () => {
    const externalProgress: TaskProgressData = {
      task_id: "task-ext-1",
      discovered: 20,
      downloading: 5,
      completed: 10,
      failed: 2,
      total: 40,
    };

    render(<TaskProgress progress={externalProgress} />);

    expect(screen.getByText("task-ext-1")).toBeInTheDocument();
    expect(screen.getByText("20")).toBeInTheDocument();
  });

  it("shows connection status indicator", () => {
    mockUseWebSocket.mockReturnValue({
      progress: null,
      status: "connecting",
      reconnect: vi.fn(),
    });

    render(<TaskProgress />);

    expect(screen.getByText("连接中...")).toBeInTheDocument();
  });

  it("renders progress bars with correct percentages", () => {
    const progressData: TaskProgressData = {
      task_id: "task-bar-1",
      discovered: 50,
      downloading: 0,
      completed: 50,
      failed: 0,
      total: 100,
    };

    mockUseWebSocket.mockReturnValue({
      progress: progressData,
      status: "connected",
      reconnect: vi.fn(),
    });

    render(<TaskProgress />);

    const progressBars = screen.getAllByRole("progressbar");
    expect(progressBars.length).toBe(4);

    // Check discovered bar (50/100 = 50%)
    const discoveredBar = progressBars[0];
    expect(discoveredBar).toHaveAttribute("aria-valuenow", "50");
    expect(discoveredBar).toHaveAttribute("aria-valuemax", "100");
  });
});

// ---------------------------------------------------------------------------
// TasksPage integration tests
// ---------------------------------------------------------------------------

describe("TasksPage", () => {
  it("renders all three sub-components", async () => {
    mockListTasks.mockResolvedValue([]);

    render(<TasksPage />);

    expect(screen.getByText("任务管理")).toBeInTheDocument();
    expect(screen.getByText("提交抓取任务")).toBeInTheDocument();
    expect(screen.getByText("实时进度")).toBeInTheDocument();
    expect(screen.getByText("任务列表")).toBeInTheDocument();
  });

  it("refreshes task list after form submission", async () => {
    mockListTasks.mockResolvedValue([]);
    mockCreateTask.mockResolvedValue({ id: "new-task", status: "pending" });

    render(<TasksPage />);

    // Wait for initial load
    await waitFor(() => {
      expect(mockListTasks).toHaveBeenCalledTimes(1);
    });

    // Fill and submit form
    fireEvent.change(screen.getByLabelText("会议 Key"), {
      target: { value: "conf/uist/uist2024" },
    });
    fireEvent.click(screen.getByRole("button", { name: "提交任务" }));

    // Wait for task creation and list refresh
    await waitFor(() => {
      expect(mockCreateTask).toHaveBeenCalled();
    });

    await waitFor(() => {
      expect(mockListTasks).toHaveBeenCalledTimes(2);
    });
  });
});
