import type { AnchorHTMLAttributes, ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import rehypeSanitize from "rehype-sanitize";
import type { AnswerResponse, CitationDto } from "@/types/api";
import { CitationList } from "./Citations";

function linkedAnswer(answer: string, citations: CitationDto[]): string {
  const labels = new Set(citations.map((citation) => citation.citationId));
  return answer.replace(/\[(S\d+)\]/g, (whole, label: string) =>
    labels.has(label) ? `[${label}](#citation-${label})` : whole,
  );
}

function SafeAnchor({
  href,
  children,
}: AnchorHTMLAttributes<HTMLAnchorElement>): ReactNode {
  const target = href ?? "";
  if (target.startsWith("#citation-")) {
    return (
      <a
        href={target}
        className="font-semibold text-accent underline underline-offset-2"
      >
        {children}
      </a>
    );
  }
  if (/^https?:\/\//i.test(target)) {
    return (
      <a
        href={target}
        target="_blank"
        rel="noopener noreferrer"
        className="text-accent underline underline-offset-2"
      >
        {children}
      </a>
    );
  }
  return <>{children}</>;
}

export function AnswerView({ result }: { result: AnswerResponse }) {
  return (
    <section aria-labelledby="answer-heading" className="mt-8">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="answer-heading" className="text-lg font-semibold">
          Answer
        </h2>
        <p className="text-sm text-subtle tabular">
          {result.model ?? "no model"} · {result.attempts} attempt
          {result.attempts === 1 ? "" : "s"} · {result.latencyMs} ms
        </p>
      </div>
      <div
        aria-live="polite"
        className={`panel mt-4 break-words p-5 text-lg leading-8 ${result.insufficientEvidence ? "border-warning/40 bg-warning/5" : ""}`}
      >
        {result.insufficientEvidence ? (
          <p className="font-medium text-ink">{result.answer}</p>
        ) : (
          <div className="[&>p]:mb-4 [&>ul]:list-disc [&>ul]:pl-5">
            <ReactMarkdown
              rehypePlugins={[rehypeSanitize]}
              components={{ a: SafeAnchor }}
            >
              {linkedAnswer(result.answer, result.citations)}
            </ReactMarkdown>
          </div>
        )}
      </div>
      {result.insufficientEvidence ? (
        <p className="mt-3 text-sm text-subtle">
          No citations are shown because the available evidence was
          insufficient.
        </p>
      ) : null}
      <p className="mt-3 text-sm text-subtle">Reference: {result.requestId}</p>
      <CitationList citations={result.citations} />
    </section>
  );
}
