import { useEffect, useRef, useState, type FormEvent } from "react";
import { PageHeader } from "@/components/ui/Dialog";
import { Button } from "@/components/ui/Button";
import { Textarea } from "@/components/ui/FormControls";
import { EmptyState, ErrorState, Skeleton } from "@/components/feedback/States";
import { ApiError } from "@/services/api/client";
import { answersApi } from "@/services/api/answers";
import { documentsApi } from "@/services/api/documents";
import { MAX_DOCUMENT_FILTERS, MAX_QUESTION_CHARS } from "@/utils/format";
import type { AnswerResponse, UserDto } from "@/types/api";
import { AnswerView } from "./AnswerView";

export function AskPage() {
  const [question, setQuestion] = useState("");
  const [documents, setDocuments] = useState<UserDto[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [filterLoading, setFilterLoading] = useState(true);
  const [result, setResult] = useState<AnswerResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [validation, setValidation] = useState<string | null>(null);
  const controller = useRef<AbortController | null>(null);

  useEffect(() => {
    const ac = new AbortController();
    void documentsApi
      .list({ status: "ready", limit: 100, signal: ac.signal })
      .then((data) => setDocuments(data.items))
      .catch((caught: unknown) => {
        if (caught instanceof ApiError && !ac.signal.aborted) setError(caught);
      })
      .finally(() => {
        if (!ac.signal.aborted) setFilterLoading(false);
      });
    return () => ac.abort();
  }, []);

  useEffect(() => () => controller.current?.abort(), []);

  function toggleDocument(id: string) {
    setSelected((current) => {
      if (current.includes(id)) return current.filter((value) => value !== id);
      if (current.length >= MAX_DOCUMENT_FILTERS) return current;
      return [...current, id];
    });
  }

  async function submitQuestion() {
    setValidation(null);
    setError(null);
    const trimmed = question.trim();
    if (!trimmed) {
      setValidation("Enter a question.");
      return;
    }
    if (trimmed.length > MAX_QUESTION_CHARS) {
      setValidation(
        `Questions must be ${MAX_QUESTION_CHARS} characters or fewer.`,
      );
      return;
    }
    controller.current?.abort();
    const ac = new AbortController();
    controller.current = ac;
    setBusy(true);
    try {
      setResult(
        await answersApi.answer(
          {
            question: trimmed,
            documentIds: selected.length ? selected : undefined,
          },
          ac.signal,
        ),
      );
    } catch (caught) {
      if (ac.signal.aborted) return;
      setError(
        caught instanceof ApiError
          ? caught
          : new ApiError({
              status: 0,
              code: "network_error",
              message: "The answer request failed.",
              details: null,
            }),
      );
    } finally {
      if (!ac.signal.aborted) setBusy(false);
    }
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void submitQuestion();
  }

  return (
    <>
      <PageHeader
        eyebrow="Workspace / Knowledge"
        title="Ask your documents"
        description="Answers are generated only from the retrieved source chunks. Every factual claim is mapped to a verified citation."
      />

      <section className="panel p-5 sm:p-6" aria-labelledby="question-heading">
        <h2 id="question-heading" className="text-lg font-semibold">
          Question
        </h2>
        <form onSubmit={onSubmit} className="mt-4" noValidate>
          <Textarea
            id="question"
            label="What would you like to know?"
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            maxLength={MAX_QUESTION_CHARS}
            hint={`${question.length}/${MAX_QUESTION_CHARS} characters`}
            error={validation}
            placeholder="e.g. How long are records retained?"
            disabled={busy}
          />

          <fieldset className="mt-5">
            <legend className="text-sm font-medium text-ink">
              Limit to documents (optional)
            </legend>
            <p className="mt-1 text-sm text-subtle">
              Choose up to {MAX_DOCUMENT_FILTERS}. Leave empty to search all
              ready documents.
            </p>
            {filterLoading ? <Skeleton className="mt-3 h-20 w-full" /> : null}
            {!filterLoading && documents.length === 0 ? (
              <p className="mt-3 text-sm text-subtle">
                No ready documents are available yet.
              </p>
            ) : null}
            <div className="mt-3 grid max-h-56 gap-2 overflow-y-auto rounded-sm border border-line p-3 sm:grid-cols-2">
              {documents.map((document) => (
                <label
                  key={document.id}
                  className="flex min-w-0 cursor-pointer items-start gap-2 text-sm"
                >
                  <input
                    type="checkbox"
                    className="mt-0.5 h-4 w-4 accent-[var(--accent)]"
                    checked={selected.includes(document.id)}
                    onChange={() => toggleDocument(document.id)}
                    disabled={busy}
                  />
                  <span className="min-w-0 break-words">
                    {document.filename}
                  </span>
                </label>
              ))}
            </div>
          </fieldset>

          {error ? (
            <div className="mt-5">
              <ErrorState
                message={error.message}
                requestId={error.requestId}
                onRetry={() => void submitQuestion()}
              />
            </div>
          ) : null}

          <div className="mt-6 flex flex-wrap items-center gap-3">
            <Button type="submit" variant="primary" loading={busy}>
              {busy ? "Searching sources…" : "Get grounded answer"}
            </Button>
            {busy ? (
              <Button type="button" onClick={() => controller.current?.abort()}>
                Cancel
              </Button>
            ) : null}
          </div>
        </form>
      </section>

      {!result && !busy ? (
        <div className="mt-8">
          <EmptyState
            title="No answer yet"
            description="Ask a question to retrieve relevant chunks and generate a cited answer from your documents."
          />
        </div>
      ) : null}
      {busy && !result ? (
        <div className="mt-8 space-y-3" role="status" aria-live="polite">
          <Skeleton className="h-6 w-40" />
          <Skeleton className="h-32 w-full" />
        </div>
      ) : null}
      {result ? <AnswerView result={result} /> : null}
    </>
  );
}
