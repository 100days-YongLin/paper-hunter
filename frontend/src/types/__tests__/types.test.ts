/**
 * Type validation tests for frontend TypeScript types.
 *
 * Verifies that the TypeScript interfaces and enums match the expected
 * backend data model structure.
 */

import { describe, expect, it } from "vitest";
import {
  PaperStatus,
  type PaperMetadata,
  type QScoreWeights,
  type QScoreBreakdown,
  type ScoredPaper,
  type FetchTask,
  type TaskProgress,
  type Subscription,
  type CreateTaskRequest,
  type CreateTaskResponse,
  type ListPapersParams,
} from "../index";

describe("PaperStatus enum", () => {
  it("should have all expected status values", () => {
    expect(PaperStatus.AUTO_DOWNLOAD).toBe("auto_download");
    expect(PaperStatus.PENDING_REVIEW).toBe("pending_review");
    expect(PaperStatus.FOLDED).toBe("folded");
    expect(PaperStatus.DOWNLOADING).toBe("downloading");
    expect(PaperStatus.DOWNLOADED).toBe("downloaded");
    expect(PaperStatus.PAYWALL_LOCKED).toBe("paywall_locked");
    expect(PaperStatus.FAILED).toBe("failed");
  });

  it("should have exactly 7 status values", () => {
    const values = Object.values(PaperStatus);
    expect(values).toHaveLength(7);
  });
});

describe("PaperMetadata type", () => {
  it("should accept a valid paper metadata object", () => {
    const paper: PaperMetadata = {
      doi: "10.1145/12345",
      title: "Test Paper",
      authors: ["Author One", "Author Two"],
      year: 2024,
      venue: "CHI",
      source: "dblp",
      abstract: "A test abstract",
      citation_count: 42,
    };

    expect(paper.doi).toBe("10.1145/12345");
    expect(paper.authors).toHaveLength(2);
    expect(paper.year).toBe(2024);
  });

  it("should accept paper metadata with optional fields as null", () => {
    const paper: PaperMetadata = {
      doi: "10.1145/67890",
      title: "Minimal Paper",
      authors: ["Solo Author"],
      year: 2023,
      venue: "UIST",
      source: "crossref",
      abstract: null,
      citation_count: null,
    };

    expect(paper.abstract).toBeNull();
    expect(paper.citation_count).toBeNull();
  });
});

describe("QScoreWeights type", () => {
  it("should accept default weights that sum to 1.0", () => {
    const weights: QScoreWeights = {
      relevance: 0.35,
      citation: 0.25,
      recency: 0.15,
      venue: 0.25,
    };

    const sum =
      weights.relevance + weights.citation + weights.recency + weights.venue;
    expect(Math.abs(sum - 1.0)).toBeLessThan(1e-6);
  });
});

describe("QScoreBreakdown type", () => {
  it("should accept a valid breakdown", () => {
    const breakdown: QScoreBreakdown = {
      relevance: 85,
      citation_normalized: 60,
      recency: 100,
      venue: 100,
      total: 85.25,
    };

    expect(breakdown.total).toBe(85.25);
    expect(breakdown.relevance).toBe(85);
  });
});

describe("ScoredPaper type", () => {
  it("should accept a fully populated scored paper", () => {
    const paper: ScoredPaper = {
      metadata: {
        doi: "10.1145/12345",
        title: "Test Paper",
        authors: ["Author One"],
        year: 2024,
        venue: "CHI",
        source: "dblp",
      },
      qscore: {
        relevance: 85,
        citation_normalized: 60,
        recency: 100,
        venue: 100,
        total: 85.25,
      },
      status: PaperStatus.AUTO_DOWNLOAD,
      relevance_reason: "Highly relevant to LLM research",
      summary: "本文提出了一种新方法",
      topic_tag: "方法类",
      pdf_path: "papers/test.pdf",
      filename: "test.pdf",
    };

    expect(paper.status).toBe(PaperStatus.AUTO_DOWNLOAD);
    expect(paper.metadata.doi).toBe("10.1145/12345");
  });

  it("should accept a scored paper with null optional fields", () => {
    const paper: ScoredPaper = {
      metadata: {
        doi: "10.1145/99999",
        title: "Minimal",
        authors: [],
        year: 2024,
        venue: "CSCW",
        source: "dblp",
      },
      qscore: {
        relevance: 0,
        citation_normalized: 0,
        recency: 0,
        venue: 0,
        total: 0,
      },
      status: PaperStatus.FOLDED,
      relevance_reason: null,
      summary: null,
      topic_tag: null,
      pdf_path: null,
      filename: null,
    };

    expect(paper.relevance_reason).toBeNull();
  });
});

describe("FetchTask type", () => {
  it("should accept a valid task", () => {
    const task: FetchTask = {
      id: "abc-123",
      venue_key: "conf/chi/chi2024",
      issn: null,
      keywords: ["LLM", "design"],
      research_topic: "LLM in HCI",
      weights: { relevance: 0.35, citation: 0.25, recency: 0.15, venue: 0.25 },
      created_at: "2024-01-15T10:30:00Z",
      status: "pending",
    };

    expect(task.id).toBe("abc-123");
    expect(task.keywords).toHaveLength(2);
  });
});

describe("TaskProgress type", () => {
  it("should accept a valid progress object", () => {
    const progress: TaskProgress = {
      task_id: "abc-123",
      discovered: 50,
      downloading: 5,
      completed: 30,
      failed: 2,
      total: 50,
      status: "downloading",
      message: "正在下载论文...",
    };

    expect(progress.discovered).toBe(50);
    expect(progress.total).toBe(50);
  });
});

describe("Subscription type", () => {
  it("should accept a valid subscription", () => {
    const sub: Subscription = {
      id: "sub-001",
      venue_key: "conf/chi/chi2024",
      issn: null,
      keywords: ["HCI"],
      research_topic: "Human-Computer Interaction",
      cron_expression: "0 0 * * *",
      interval_hours: null,
      last_updated: "2024-01-15T10:30:00Z",
      paper_count: 42,
    };

    expect(sub.id).toBe("sub-001");
    expect(sub.paper_count).toBe(42);
  });
});

describe("API request/response types", () => {
  it("CreateTaskRequest should accept minimal input", () => {
    const req: CreateTaskRequest = {
      venue_key: "conf/chi/chi2024",
    };
    expect(req.venue_key).toBe("conf/chi/chi2024");
  });

  it("CreateTaskResponse should have id and status", () => {
    const res: CreateTaskResponse = {
      id: "task-123",
      status: "pending",
    };
    expect(res.id).toBe("task-123");
    expect(res.status).toBe("pending");
  });

  it("ListPapersParams should accept all filter options", () => {
    const params: ListPapersParams = {
      search: "LLM",
      venue: "CHI",
      year: 2024,
      min_qscore: 30,
      max_qscore: 100,
      topic_tag: "方法类",
      sort_by: "qscore",
      sort_order: "desc",
    };
    expect(params.sort_by).toBe("qscore");
  });
});
