export const ACCEPTED_EXTENSIONS = [".pdf", ".docx", ".txt"] as const;
export const MAX_UPLOAD_BYTES = 20 * 1024 * 1024;
export const MAX_QUESTION_CHARS = 2000;
export const MAX_DOCUMENT_FILTERS = 20;

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleString(undefined, {
        dateStyle: "medium",
        timeStyle: "short",
      });
}

export function isTerminalStatus(status: string): boolean {
  return status === "ready" || status === "failed";
}

export function citationLocation(citation: {
  pageStart: number | null;
  pageEnd: number | null;
  section: string | null;
}): string {
  const parts: string[] = [];
  if (citation.pageStart !== null) {
    parts.push(
      citation.pageEnd && citation.pageEnd !== citation.pageStart
        ? `pp. ${citation.pageStart}–${citation.pageEnd}`
        : `p. ${citation.pageStart}`,
    );
  }
  if (citation.section) parts.push(citation.section);
  return parts.join(" · ");
}
