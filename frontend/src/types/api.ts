export interface UserDto {
  id: string;
  filename: string;
  mimeType: string;
  sizeBytes: number;
  pageCount: number | null;
  status: "pending" | "processing" | "ready" | "failed" | "deleting";
  errorCode: string | null;
  errorMessage: string | null;
  ingestionAttempts: number;
  chunkCount: number;
  createdAt: string;
  updatedAt: string;
}

export interface DocumentList {
  items: UserDto[];
  total: number;
  limit: number;
  offset: number;
}

export interface ErrorDetails {
  fields?: Array<{ field: string; type: string; message: string }>;
  [key: string]: unknown;
}

export interface ApiErrorShape {
  code: string;
  message: string;
  details: ErrorDetails | null;
  requestId?: string;
}

export interface CitationDto {
  citationId: string;
  chunkId: string;
  documentId: string;
  documentName: string;
  chunkIndex: number;
  pageStart: number | null;
  pageEnd: number | null;
  section: string | null;
  snippet: string;
  score: number;
  contentHash: string;
  sourceAvailable: boolean;
}

export interface RetrievedChunkDto extends Omit<
  CitationDto,
  "snippet" | "sourceAvailable"
> {
  content: string;
  tokenCount: number;
}

export interface RetrievalResponse {
  question: string;
  chunks: RetrievedChunkDto[];
  context: string;
  contextTokens: number;
  chunksFound: number;
  topK: number;
  minSimilarity: number;
  insufficientEvidence: boolean;
  answerGenerated: false;
}

export interface UsageDto {
  inputTokens: number | null;
  outputTokens: number | null;
  totalTokens: number | null;
}

export interface AnswerResponse {
  answer: string;
  citations: CitationDto[];
  insufficientEvidence: boolean;
  answerGenerated: boolean;
  model: string | null;
  requestId: string;
  usage: UsageDto;
  contextTokens: number;
  attempts: number;
  latencyMs: number;
}

export interface DownloadUrlResponse {
  url: string;
  expiresAt: string;
}

export interface HealthResponse {
  status: "ok";
}

export interface ReadyResponse {
  status: "ready";
  checks: { database: "ok" };
}
