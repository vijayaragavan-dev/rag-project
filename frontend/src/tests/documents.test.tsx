import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DocumentsPage } from "@/features/documents/DocumentsPage";
import { UploadPanel } from "@/features/documents/UploadPanel";
import { documentsApi } from "@/services/api/documents";
import type { UserDto } from "@/types/api";

vi.mock("@/services/api/documents", () => ({
  documentsApi: {
    upload: vi.fn(),
    list: vi.fn(),
    retry: vi.fn(),
    remove: vi.fn(),
    downloadUrl: vi.fn(),
    get: vi.fn(),
  },
}));

const documentFixture: UserDto = {
  id: "11111111-1111-1111-1111-111111111111",
  filename: "policy.pdf",
  mimeType: "application/pdf",
  sizeBytes: 2048,
  pageCount: 3,
  status: "ready",
  errorCode: null,
  errorMessage: null,
  ingestionAttempts: 0,
  chunkCount: 4,
  createdAt: "2026-12-02T10:00:00Z",
  updatedAt: "2026-12-02T10:00:00Z",
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(documentsApi.list).mockResolvedValue({
    items: [],
    total: 0,
    limit: 20,
    offset: 0,
  });
});

describe("UploadPanel", () => {
  it("rejects unsupported files before calling the API", () => {
    const onUploaded = vi.fn();
    render(<UploadPanel onUploaded={onUploaded} />);

    fireEvent.change(screen.getByLabelText("Choose a document to upload"), {
      target: {
        files: [
          new File(["MZ"], "malware.exe", { type: "application/octet-stream" }),
        ],
      },
    });

    expect(
      screen.getByText("Choose a PDF, DOCX, or TXT file."),
    ).toBeInTheDocument();
    expect(documentsApi.upload).not.toHaveBeenCalled();
    expect(onUploaded).not.toHaveBeenCalled();
  });

  it("uploads an accepted file and reports success", async () => {
    const user = userEvent.setup();
    vi.mocked(documentsApi.upload).mockResolvedValue(documentFixture);
    const onUploaded = vi.fn();
    render(<UploadPanel onUploaded={onUploaded} />);

    await user.upload(
      screen.getByLabelText("Choose a document to upload"),
      new File(["%PDF-1.7"], "policy.pdf", { type: "application/pdf" }),
    );
    await user.click(screen.getByRole("button", { name: "Upload document" }));

    await waitFor(() =>
      expect(onUploaded).toHaveBeenCalledWith(documentFixture),
    );
    expect(documentsApi.upload).toHaveBeenCalledOnce();
  });
});

describe("DocumentsPage", () => {
  it("shows an empty state with no documents", async () => {
    render(<DocumentsPage />);
    expect(await screen.findByText("No documents yet")).toBeInTheDocument();
  });

  it("lists ready documents and their status", async () => {
    vi.mocked(documentsApi.list).mockResolvedValue({
      items: [documentFixture],
      total: 1,
      limit: 20,
      offset: 0,
    });
    render(<DocumentsPage />);
    expect(
      (await screen.findAllByRole("button", { name: "policy.pdf" })).length,
    ).toBeGreaterThan(0);
    expect(screen.getAllByText("Ready").length).toBeGreaterThan(0);
  });

  it("asks for confirmation before deleting and refreshes the list", async () => {
    const user = userEvent.setup();
    vi.mocked(documentsApi.list).mockResolvedValue({
      items: [documentFixture],
      total: 1,
      limit: 20,
      offset: 0,
    });
    vi.mocked(documentsApi.remove).mockResolvedValue(undefined);
    render(<DocumentsPage />);

    const deleteButton = await screen.findByRole("button", {
      name: "Delete policy.pdf",
    });
    await user.click(deleteButton);
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText("Delete document?")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Delete" }));

    await waitFor(() =>
      expect(documentsApi.remove).toHaveBeenCalledWith(documentFixture.id),
    );
    expect(await screen.findByText("Document deleted.")).toBeInTheDocument();
  });
});
