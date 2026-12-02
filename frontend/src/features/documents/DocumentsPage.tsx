import { useState } from "react";
import { PageHeader, Dialog, Toast } from "@/components/ui/Dialog";
import { Button, IconButton } from "@/components/ui/Button";
import { Select } from "@/components/ui/FormControls";
import {
  EmptyState,
  ErrorState,
  Skeleton,
  StatusBadge,
} from "@/components/feedback/States";
import { ApiError } from "@/services/api/client";
import { documentsApi } from "@/services/api/documents";
import { useDocuments } from "./useDocuments";
import { UploadPanel } from "./UploadPanel";
import { formatBytes, formatDate } from "@/utils/format";
import type { UserDto } from "@/types/api";

const PAGE_SIZE = 20;

function safeMessage(caught: unknown, fallback: string): string {
  return caught instanceof ApiError ? caught.message : fallback;
}

export function DocumentsPage() {
  const [status, setStatus] = useState<
    "" | "pending" | "processing" | "ready" | "failed"
  >("");
  const [offset, setOffset] = useState(0);
  const { data, loading, error, reload, setData } = useDocuments(
    status || undefined,
    PAGE_SIZE,
    offset,
  );
  const [toast, setToast] = useState<string | null>(null);
  const [confirmId, setConfirmId] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [detail, setDetail] = useState<UserDto | null>(null);

  const patchDocument = (next: UserDto) => {
    setData((current) => ({
      ...current,
      items: current.items.map((item) => (item.id === next.id ? next : item)),
    }));
    setDetail((current) => (current?.id === next.id ? next : current));
  };

  async function onRetry(document: UserDto) {
    setBusyId(document.id);
    try {
      patchDocument(await documentsApi.retry(document.id));
      setToast("Processing restarted.");
    } catch (caught) {
      setToast(safeMessage(caught, "Retry failed."));
    } finally {
      setBusyId(null);
    }
  }

  async function onDelete() {
    if (!confirmId) return;
    const id = confirmId;
    setBusyId(id);
    try {
      await documentsApi.remove(id);
      setData((current) => ({
        ...current,
        items: current.items.filter((item) => item.id !== id),
        total: Math.max(0, current.total - 1),
      }));
      setDetail((current) => (current?.id === id ? null : current));
      setToast("Document deleted.");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 404) {
        setData((current) => ({
          ...current,
          items: current.items.filter((item) => item.id !== id),
        }));
        setToast("Document was already removed.");
      } else {
        setToast(safeMessage(caught, "Delete failed."));
      }
    } finally {
      setBusyId(null);
      setConfirmId(null);
    }
  }

  async function onDownload(document: UserDto) {
    setBusyId(document.id);
    try {
      const { url } = await documentsApi.downloadUrl(document.id);
      const anchor = window.document.createElement("a");
      anchor.href = url;
      anchor.download = document.filename;
      anchor.rel = "noopener noreferrer";
      window.document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
    } catch (caught) {
      setToast(safeMessage(caught, "Download is unavailable."));
    } finally {
      setBusyId(null);
    }
  }

  return (
    <>
      <PageHeader
        eyebrow="Workspace / Library"
        title="Documents"
        description="Upload source material, monitor processing, and manage the documents available for questions."
      />

      <UploadPanel
        onUploaded={(created) => {
          setData((current) => ({
            ...current,
            items: [created, ...current.items],
            total: current.total + 1,
          }));
          setToast("Upload received. Processing has started.");
          void reload();
        }}
      />

      <section className="mt-8" aria-labelledby="library-heading">
        <div className="mb-4 flex flex-wrap items-end justify-between gap-4">
          <div>
            <h2 id="library-heading" className="text-xl font-semibold">
              Your library
            </h2>
            <p className="text-sm text-subtle">
              {data.total} document{data.total === 1 ? "" : "s"}
            </p>
          </div>
          <div className="w-full sm:w-56">
            <Select
              id="status-filter"
              label="Filter by status"
              value={status}
              onChange={(event) => {
                setStatus(event.target.value as typeof status);
                setOffset(0);
              }}
            >
              <option value="">All statuses</option>
              <option value="pending">Queued</option>
              <option value="processing">Processing</option>
              <option value="ready">Ready</option>
              <option value="failed">Failed</option>
            </Select>
          </div>
        </div>

        {error ? (
          <ErrorState
            message={error.message}
            requestId={error.requestId}
            onRetry={() => void reload()}
          />
        ) : null}
        {loading && data.items.length === 0 ? (
          <div className="space-y-2" role="status" aria-live="polite">
            <Skeleton className="h-16 w-full" />
            <Skeleton className="h-16 w-full" />
            <Skeleton className="h-16 w-full" />
          </div>
        ) : null}
        {!loading && data.items.length === 0 && !error ? (
          <EmptyState
            title="No documents yet"
            description="Upload a PDF, DOCX, or TXT file to begin building your private knowledge base."
          />
        ) : null}

        {data.items.length > 0 ? (
          <>
            <div className="panel hidden overflow-hidden md:block">
              <table className="w-full border-collapse text-base">
                <thead className="bg-muted/60 text-left text-sm uppercase tracking-wide text-subtle">
                  <tr>
                    <th scope="col" className="px-4 py-3 font-medium">
                      Document
                    </th>
                    <th scope="col" className="px-4 py-3 font-medium">
                      Type
                    </th>
                    <th scope="col" className="px-4 py-3 font-medium">
                      Uploaded
                    </th>
                    <th scope="col" className="px-4 py-3 font-medium">
                      Status
                    </th>
                    <th
                      scope="col"
                      className="px-4 py-3 text-right font-medium"
                    >
                      Actions
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {data.items.map((item) => (
                    <tr key={item.id} className="hover:bg-muted/40">
                      <td className="px-4 py-3">
                        <button
                          type="button"
                          onClick={() => setDetail(item)}
                          className="break-words text-left font-medium text-ink underline-offset-2 hover:underline"
                        >
                          {item.filename}
                        </button>
                        <p className="text-sm text-subtle tabular">
                          {formatBytes(item.sizeBytes)} · {item.chunkCount}{" "}
                          chunks
                        </p>
                      </td>
                      <td className="px-4 py-3 text-sm text-subtle">
                        {item.mimeType.split("/").pop()?.toUpperCase()}
                      </td>
                      <td className="px-4 py-3 text-sm text-subtle tabular">
                        {formatDate(item.createdAt)}
                      </td>
                      <td className="px-4 py-3">
                        <StatusBadge status={item.status} />
                        {item.errorCode ? (
                          <p className="mt-1 text-sm text-danger">
                            {item.errorCode}
                          </p>
                        ) : null}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex justify-end gap-2">
                          {item.status === "failed" ? (
                            <Button
                              size="sm"
                              onClick={() => void onRetry(item)}
                              disabled={busyId === item.id}
                            >
                              Retry
                            </Button>
                          ) : null}
                          {item.status === "ready" ? (
                            <Button
                              size="sm"
                              onClick={() => void onDownload(item)}
                              disabled={busyId === item.id}
                            >
                              Download
                            </Button>
                          ) : null}
                          <IconButton
                            label={`Delete ${item.filename}`}
                            onClick={() => setConfirmId(item.id)}
                            disabled={busyId === item.id}
                          >
                            ×
                          </IconButton>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="space-y-3 md:hidden">
              {data.items.map((item) => (
                <article key={item.id} className="panel p-4">
                  <div className="flex items-start justify-between gap-3">
                    <button
                      type="button"
                      onClick={() => setDetail(item)}
                      className="min-w-0 break-words text-left font-medium text-ink"
                    >
                      {item.filename}
                    </button>
                    <StatusBadge status={item.status} />
                  </div>
                  <p className="mt-1 text-sm text-subtle tabular">
                    {formatBytes(item.sizeBytes)} · {formatDate(item.createdAt)}
                  </p>
                  {item.errorMessage ? (
                    <p className="mt-2 text-sm text-danger">
                      {item.errorMessage}
                    </p>
                  ) : null}
                  <div className="mt-3 flex flex-wrap gap-2">
                    {item.status === "failed" ? (
                      <Button
                        size="sm"
                        onClick={() => void onRetry(item)}
                        disabled={busyId === item.id}
                      >
                        Retry
                      </Button>
                    ) : null}
                    {item.status === "ready" ? (
                      <Button
                        size="sm"
                        onClick={() => void onDownload(item)}
                        disabled={busyId === item.id}
                      >
                        Download
                      </Button>
                    ) : null}
                    <Button
                      size="sm"
                      variant="danger"
                      onClick={() => setConfirmId(item.id)}
                      disabled={busyId === item.id}
                    >
                      Delete
                    </Button>
                  </div>
                </article>
              ))}
            </div>

            <div className="mt-4 flex items-center justify-between gap-4">
              <Button
                size="sm"
                onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                disabled={offset === 0}
              >
                Previous
              </Button>
              <p className="text-sm text-subtle tabular">
                {data.total === 0 ? 0 : offset + 1}–
                {Math.min(offset + PAGE_SIZE, data.total)} of {data.total}
              </p>
              <Button
                size="sm"
                onClick={() => setOffset(offset + PAGE_SIZE)}
                disabled={offset + PAGE_SIZE >= data.total}
              >
                Next
              </Button>
            </div>
          </>
        ) : null}
      </section>

      <Dialog
        open={Boolean(confirmId)}
        title="Delete document?"
        description="The document, its extracted chunks, and the stored original will be removed. This cannot be undone."
        confirmLabel={busyId ? "Deleting…" : "Delete"}
        danger
        busy={Boolean(busyId)}
        onConfirm={() => void onDelete()}
        onCancel={() => setConfirmId(null)}
      />

      {detail ? (
        <section className="panel mt-6 p-5" aria-labelledby="detail-heading">
          <div className="flex items-start justify-between gap-4">
            <div className="min-w-0">
              <h2
                id="detail-heading"
                className="break-words text-lg font-semibold"
              >
                {detail.filename}
              </h2>
              <p className="mt-1 text-sm text-subtle tabular">
                {formatBytes(detail.sizeBytes)} · {detail.mimeType}
              </p>
            </div>
            <Button size="sm" onClick={() => setDetail(null)}>
              Close
            </Button>
          </div>
          <dl className="mt-4 grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <dt className="text-subtle">Status</dt>
              <dd className="mt-1">
                <StatusBadge status={detail.status} />
              </dd>
            </div>
            <div>
              <dt className="text-subtle">Pages</dt>
              <dd className="mt-1 tabular">{detail.pageCount ?? "—"}</dd>
            </div>
            <div>
              <dt className="text-subtle">Chunks</dt>
              <dd className="mt-1 tabular">{detail.chunkCount}</dd>
            </div>
            <div>
              <dt className="text-subtle">Attempts</dt>
              <dd className="mt-1 tabular">{detail.ingestionAttempts}</dd>
            </div>
            <div>
              <dt className="text-subtle">Uploaded</dt>
              <dd className="mt-1 tabular">{formatDate(detail.createdAt)}</dd>
            </div>
            <div>
              <dt className="text-subtle">Updated</dt>
              <dd className="mt-1 tabular">{formatDate(detail.updatedAt)}</dd>
            </div>
            {detail.errorCode ? (
              <div className="sm:col-span-2">
                <dt className="text-subtle">Failure</dt>
                <dd className="mt-1 text-danger">
                  {detail.errorCode}: {detail.errorMessage}
                </dd>
              </div>
            ) : null}
          </dl>
        </section>
      ) : null}

      {toast ? (
        <Toast message={toast} onDismiss={() => setToast(null)} />
      ) : null}
    </>
  );
}
