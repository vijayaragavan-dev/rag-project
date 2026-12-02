import type { CitationDto } from "@/types/api";
import { citationLocation } from "@/utils/format";

export function CitationList({ citations }: { citations: CitationDto[] }) {
  if (citations.length === 0) return null;
  return (
    <section aria-labelledby="sources-heading" className="mt-8">
      <h2 id="sources-heading" className="text-lg font-semibold">
        Sources
      </h2>
      <p className="mt-1 text-sm text-subtle">
        These are the exact retrieved chunks used to build the answer.
      </p>
      <ol className="mt-4 space-y-3">
        {citations.map((citation) => (
          <li
            key={`${citation.documentId}-${citation.chunkId}`}
            id={`citation-${citation.citationId}`}
            className="panel scroll-mt-24 p-4"
          >
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <p className="font-medium text-ink">
                <span className="mr-2 rounded-sm bg-accentSoft px-1.5 py-0.5 text-sm font-semibold text-accent">
                  {citation.citationId}
                </span>
                {citation.documentName}
              </p>
              <p className="text-sm text-subtle tabular">
                score {citation.score.toFixed(3)}
              </p>
            </div>
            {citationLocation(citation) ? (
              <p className="mt-1 text-sm text-subtle">
                {citationLocation(citation)}
              </p>
            ) : null}
            <p className="mt-3 break-words border-l-2 border-line pl-3 text-base leading-relaxed text-ink">
              {citation.snippet}
            </p>
            {!citation.sourceAvailable ? (
              <p className="mt-2 text-sm text-warning">
                Source no longer available.
              </p>
            ) : null}
          </li>
        ))}
      </ol>
    </section>
  );
}
