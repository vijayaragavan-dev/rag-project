import { useRef, useState, type DragEvent, type FormEvent } from "react";
import { Button } from "@/components/ui/Button";
import { ErrorState } from "@/components/feedback/States";
import { documentsApi } from "@/services/api/documents";
import { ApiError } from "@/services/api/client";
import {
  ACCEPTED_EXTENSIONS,
  MAX_UPLOAD_BYTES,
  formatBytes,
} from "@/utils/format";
import type { UserDto } from "@/types/api";

function validationMessage(file: File): string | null {
  const lower = file.name.toLowerCase();
  if (!ACCEPTED_EXTENSIONS.some((extension) => lower.endsWith(extension))) {
    return "Choose a PDF, DOCX, or TXT file.";
  }
  if (file.size === 0) return "The file is empty.";
  if (file.size > MAX_UPLOAD_BYTES)
    return `The file exceeds the ${formatBytes(MAX_UPLOAD_BYTES)} limit.`;
  return null;
}

export function UploadPanel({
  onUploaded,
}: {
  onUploaded: (document: UserDto) => void;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [dragActive, setDragActive] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [requestId, setRequestId] = useState<string | undefined>();

  function select(next: File | null) {
    setError(null);
    setRequestId(undefined);
    if (!next) return;
    const problem = validationMessage(next);
    if (problem) {
      setFile(null);
      setError(problem);
      return;
    }
    setFile(next);
  }

  function onDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragActive(false);
    select(event.dataTransfer.files[0] ?? null);
  }

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file) return;
    setBusy(true);
    setError(null);
    setRequestId(undefined);
    try {
      const created = await documentsApi.upload(file);
      onUploaded(created);
      setFile(null);
      if (inputRef.current) inputRef.current.value = "";
    } catch (caught) {
      if (caught instanceof ApiError) {
        setError(caught.message);
        setRequestId(caught.requestId);
      } else {
        setError("The upload could not be completed.");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel p-5 sm:p-6" aria-labelledby="upload-heading">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="upload-heading" className="text-lg font-semibold">
          Add a document
        </h2>
        <p className="text-sm text-subtle">
          PDF, DOCX or TXT · up to {formatBytes(MAX_UPLOAD_BYTES)}
        </p>
      </div>
      <form onSubmit={onSubmit} className="mt-4" noValidate>
        <div
          onDragOver={(event) => {
            event.preventDefault();
            setDragActive(true);
          }}
          onDragLeave={() => setDragActive(false)}
          onDrop={onDrop}
          className={`flex flex-col items-center justify-center rounded-sm border border-dashed px-4 py-8 text-center transition-colors ${dragActive ? "border-accent bg-accentSoft" : "border-line bg-muted/40"}`}
        >
          <p className="text-base font-medium">
            Drop a file here, or choose one
          </p>
          <p className="mt-1 text-sm text-subtle">
            Selected files stay private and are processed on the server.
          </p>
          <label htmlFor="document-file" className="sr-only">
            Choose a document to upload
          </label>
          <input
            ref={inputRef}
            id="document-file"
            type="file"
            accept={ACCEPTED_EXTENSIONS.join(",")}
            className="mt-4 w-full max-w-xs text-sm file:mr-3 file:rounded-sm file:border file:border-line file:bg-surface file:px-3 file:py-2 file:text-ink"
            onChange={(event) => select(event.target.files?.[0] ?? null)}
          />
        </div>
        {file ? (
          <p className="mt-3 text-sm text-ink">
            Ready to upload: <strong>{file.name}</strong> (
            {formatBytes(file.size)})
          </p>
        ) : null}
        {error ? (
          <div className="mt-4">
            <ErrorState message={error} requestId={requestId} />
          </div>
        ) : null}
        <div className="mt-5 flex justify-end">
          <Button
            type="submit"
            variant="primary"
            disabled={!file}
            loading={busy}
          >
            Upload document
          </Button>
        </div>
      </form>
    </section>
  );
}
