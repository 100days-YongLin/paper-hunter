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
  getCfStatus: vi.fn().mockResolvedValue({ status: "idle", message: "", has_valid_session: false, expires_at: null }),
  triggerCfVerify: vi.fn(),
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
  it("renders the form with conference chips and submit button", () => {
    render(<TaskForm />);

    expect(screen.getByText("新建抓取任务")).toBeInTheDocument();
    expect(screen.getByText("选择会议")).toBeInTheDocument();
    expect(screen.getByText("CHI")).toBeInTheDocument();
    expect(screen.getByText("UIST")).toBeInTheDocument();
    expect(screen.getByText("开始抓取")).toBeInTheDocument();
  });

  it("shows error when no conference selected and no custom key", async () => {
    render(<TaskForm />);

    fireEvent.click(screen.getByText("开始抓取"));

    await waitFor(() => {
      expect(screen.getByText("请选择会议或输入自定义 Key")).toBeInTheDocument();
    });

    expect(mockCreateTask).not.toHaveBeenCalled();
  });

  it("submits tasks when conferences are selected", async () => {
    mockCreateTask.mockResolvedValue({ id: "task-abc123", status: "pending" });

    render(<TaskForm />);

    // Select CHI conference
    fireEvent.click(screen.getByText("CHI"));

    fireEvent.click(screen.getByText("开始抓取"));

    await waitFor(() => {
      expect(mockCreateTask).toHaveBeenCalled();
    });

    // Should show success message
    await waitFor(() => {
      expect(screen.getByText(/已提交/)).toBeInTheDocument();
    });
  });

  it("shows error message when API call fails", async () => {
    mockCreateTask.mockRejectedValue(new Error("HTTP 500: Internal Server Error"));

    render(<TaskForm />);

    // Select a conference
    fireEvent.click(screen.getByText("CHI"));
    fireEvent.click(screen.getByText("开始抓取"));

    await waitFor(() => {
      expect(screen.getByText("HTTP 500: Internal Server Error")).toBeInTheDocument();
    });
  });
});

// ---------------------------------------------------------------------------
// TaskList tests
// ---------------------------------------------------------------------------

describe("TaskList", () => {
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
    ];
    mockListTasks.mockResolvedValue(mockTasks);

    render(<TaskList />);

    await waitFor(() => {
      expect(screen.getByText("conf/chi/chi2024")).toBeInTheDocument();
    });

    expect(screen.getByText("LLM, HCI")).toBeInTheDocument();
    expect(screen.getByText("完成")).toBeInTheDocument();
  });

  it("renders nothing when no tasks exist", async () => {
    mockListTasks.mockResolvedValue([]);

    const { container } = render(<TaskList />);

    // The compact TaskList renders nothing when empty
    await waitFor(() => {
      expect(mockListTasks).toHaveBeenCalled();
    });

    // Wait for loading to finish, then check it's empty
    await new Promise((r) => setTimeout(r, 100));
    expect(container.textContent).toBe("");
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
    expect(screen.getByText("等待任务启动...")).toBeInTheDocument();
  });

  it("shows progress data from WebSocket", () => {
    const progressData: TaskProgressData = {
      task_id: "task-ws-1",
      discovered: 50,
      downloading: 10,
      completed: 35,
      failed: 5,
      total: 100,
      status: "downloading",
      message: "下载进度: 35 完成, 5 失败",
    };

    mockUseWebSocket.mockReturnValue({
      progress: progressData,
      status: "connected",
      reconnect: vi.fn(),
    });

    render(<TaskProgress />);

    // Check summary stats
    expect(screen.getByText("50")).toBeInTheDocument();
    expect(screen.getByText("10")).toBeInTheDocument();
    expect(screen.getByText("35")).toBeInTheDocument();
    expect(screen.getByText("5")).toBeInTheDocument();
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
      status: "downloading",
      message: "",
    };

    render(<TaskProgress progress={externalProgress} />);

    expect(screen.getByText("20")).toBeInTheDocument();
  });

  it("shows connection status indicator", () => {
    mockUseWebSocket.mockReturnValue({
      progress: null,
      status: "connecting",
      reconnect: vi.fn(),
    });

    render(<TaskProgress />);

    expect(screen.getByText("连接中")).toBeInTheDocument();
  });

  it("renders progress bars with correct percentages", () => {
    const progressData: TaskProgressData = {
      task_id: "task-bar-1",
      discovered: 50,
      downloading: 0,
      completed: 50,
      failed: 0,
      total: 100,
      status: "done",
      message: "任务完成！",
    };

    mockUseWebSocket.mockReturnValue({
      progress: progressData,
      status: "connected",
      reconnect: vi.fn(),
    });

    render(<TaskProgress />);

    const progressBars = screen.getAllByRole("progressbar");
    expect(progressBars.length).toBe(1);

    const downloadBar = progressBars[0];
    expect(downloadBar).toHaveAttribute("aria-valuenow", "50");
    expect(downloadBar).toHaveAttribute("aria-valuemax", "100");
  });
});

// ---------------------------------------------------------------------------
// TasksPage integration tests
// ---------------------------------------------------------------------------

describe("TasksPage", () => {
  it("renders form, CF verification, and progress components", async () => {
    mockListTasks.mockResolvedValue([]);

    render(<TasksPage />);

    expect(screen.getByText("新建抓取任务")).toBeInTheDocument();
    expect(screen.getByText("实时进度")).toBeInTheDocument();
    expect(screen.getByText("ACM 下载")).toBeInTheDocument();
  });

  it("refreshes task list after form submission", async () => {
    mockListTasks.mockResolvedValue([]);
    mockCreateTask.mockResolvedValue({ id: "new-task", status: "pending" });

    render(<TasksPage />);

    await waitFor(() => {
      expect(mockListTasks).toHaveBeenCalledTimes(1);
    });

    // Select a conference and submit
    fireEvent.click(screen.getByText("CHI"));
    fireEvent.click(screen.getByText("开始抓取"));

    await waitFor(() => {
      expect(mockCreateTask).toHaveBeenCalled();
    });

    await waitFor(() => {
      expect(mockListTasks).toHaveBeenCalledTimes(2);
    });
  });
});
