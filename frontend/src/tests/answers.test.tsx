import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AskPage } from "@/features/answers/AskPage";
import { AnswerView } from "@/features/answers/AnswerView";
import { answersApi } from "@/services/api/answers";
import { documentsApi } from "@/services/api/documents";
import { ApiError } from "@/services/api/client";
import type { AnswerResponse, CitationDto } from "@/types/api";

vi.mock("@/services/api/answers", () => ({
  answersApi: { answer: vi.fn(), retrieve: vi.fn() },
}));
vi.mock("@/services/api/documents", () => ({
  documentsApi: {
    list: vi.fn(),
    upload: vi.fn(),
    remove: vi.fn(),
    retry: vi.fn(),
    downloadUrl: vi.fn(),
    get: vi.fn(),
  },
}));

const citation: CitationDto = {
  citationId: "S1",
  chunkId: "chunk-1",
  documentId: "doc-1",
  documentName: "policy.pdf",
  chunkIndex: 0,
  pageStart: 3,
  pageEnd: 3,
  section: "Retention",
  snippet: "Records are retained for seven years.",
  score: 0.9123,
  contentHash: "a".repeat(64),
  sourceAvailable: true,
};

const answerFixture: AnswerResponse = {
  answer: "Records are retained for seven years [S1].",
  citations: [citation],
  insufficientEvidence: false,
  answerGenerated: true,
  model: "gemini-3.8-flash",
  requestId: "request-1",
  usage: { inputTokens: 100, outputTokens: 20, totalTokens: 120 },
  contextTokens: 40,
  attempts: 1,
  latencyMs: 12,
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(documentsApi.list).mockResolvedValue({
    items: [],
    total: 0,
    limit: 100,
    offset: 0,
  });
});

describe("AskPage", () => {
  it("renders a grounded answer with a validated citation", async () => {
    const user = userEvent.setup();
    vi.mocked(answersApi.answer).mockResolvedValue(answerFixture);
    render(<AskPage />);

    await user.type(
      screen.getByLabelText("What would you like to know?"),
      "How long are records retained?",
    );
    await user.click(
      screen.getByRole("button", { name: "Get grounded answer" }),
    );

    expect(await screen.findByText("Answer")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "S1" })).toHaveAttribute(
      "href",
      "#citation-S1",
    );
    expect(screen.getByText("policy.pdf")).toBeInTheDocument();
    expect(screen.getByText(/p\. 3/)).toBeInTheDocument();
    expect(
      screen.getByText("Records are retained for seven years."),
    ).toBeInTheDocument();
  });

  it("shows insufficient-evidence responses without citations or a model name", async () => {
    const user = userEvent.setup();
    vi.mocked(answersApi.answer).mockResolvedValue({
      ...answerFixture,
      answer:
        "The available documents do not contain enough information to answer this question.",
      citations: [],
      insufficientEvidence: true,
      answerGenerated: false,
      model: null,
    });
    render(<AskPage />);

    await user.type(
      screen.getByLabelText("What would you like to know?"),
      "Unknown fact?",
    );
    await user.click(
      screen.getByRole("button", { name: "Get grounded answer" }),
    );

    expect(
      await screen.findByText(/do not contain enough information/),
    ).toBeInTheDocument();
    expect(screen.queryByText("Sources")).not.toBeInTheDocument();
    expect(screen.getByText(/no model/)).toBeInTheDocument();
  });

  it("shows a safe error envelope message and request ID", async () => {
    const user = userEvent.setup();
    vi.mocked(answersApi.answer).mockRejectedValue(
      new ApiError({
        status: 503,
        code: "generation_unavailable",
        message: "Answer generation is temporarily unavailable.",
        details: null,
        requestId: "req-503",
      }),
    );
    render(<AskPage />);

    await user.type(
      screen.getByLabelText("What would you like to know?"),
      "Question?",
    );
    await user.click(
      screen.getByRole("button", { name: "Get grounded answer" }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Answer generation is temporarily unavailable.",
    );
    expect(screen.getByText("Reference: req-503")).toBeInTheDocument();
  });

  it("rejects an empty question before calling the API", async () => {
    const user = userEvent.setup();
    render(<AskPage />);
    await user.click(
      screen.getByRole("button", { name: "Get grounded answer" }),
    );
    expect(await screen.findByText("Enter a question.")).toBeInTheDocument();
    expect(answersApi.answer).not.toHaveBeenCalled();
  });
});

describe("AnswerView", () => {
  it("does not link unverified citation labels and strips raw HTML", () => {
    render(
      <AnswerView
        result={{
          ...answerFixture,
          answer: "Unknown [S9]. <script>alert(1)</script>",
        }}
      />,
    );
    const sources = screen.getByRole("heading", { name: "Sources" });
    expect(sources).toBeInTheDocument();
    expect(
      within(screen.getByRole("list")).queryByText("S9"),
    ).not.toBeInTheDocument();
    expect(document.querySelector("script")).toBeNull();
  });
});
