import type { ApiErrorShape, ErrorDetails } from "@/types/api";

const BASE_URL = (
  import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000"
).replace(/\/$/, "");
const DEFAULT_TIMEOUT_MS = 30_000;

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: ErrorDetails | null;
  readonly requestId?: string;
  readonly retryAfter?: number;

  constructor(init: {
    status: number;
    code: string;
    message: string;
    details: ErrorDetails | null;
    requestId?: string;
    retryAfter?: number;
  }) {
    super(init.message);
    this.name = "ApiError";
    this.status = init.status;
    this.code = init.code;
    this.details = init.details;
    this.requestId = init.requestId;
    this.retryAfter = init.retryAfter;
  }
}

type TokenProvider = () => Promise<string | null>;
type RefreshProvider = () => Promise<boolean>;
type UnauthorizedHandler = () => void;

let tokenProvider: TokenProvider = async () => null;
let refreshProvider: RefreshProvider | null = null;
let unauthorizedHandler: UnauthorizedHandler = () => undefined;

export function configureApi(options: {
  getAccessToken: TokenProvider;
  refreshToken?: RefreshProvider;
  onUnauthorized?: UnauthorizedHandler;
}): void {
  tokenProvider = options.getAccessToken;
  refreshProvider = options.refreshToken ?? null;
  unauthorizedHandler = options.onUnauthorized ?? (() => undefined);
}

function retryAfterOf(header: string | null): number | undefined {
  if (!header) return undefined;
  const seconds = Number(header);
  return Number.isFinite(seconds) && seconds >= 0 ? seconds : undefined;
}

function decodeError(
  status: number,
  body: unknown,
  retryAfter?: number,
): ApiError {
  const envelope = (body as { error?: ApiErrorShape } | null)?.error;
  if (
    !envelope ||
    typeof envelope.code !== "string" ||
    typeof envelope.message !== "string"
  ) {
    return new ApiError({
      status,
      code: status === 0 ? "network_error" : "request_failed",
      message:
        status === 0
          ? "The service could not be reached."
          : "The request failed.",
      details: null,
      retryAfter,
    });
  }
  return new ApiError({
    status,
    code: envelope.code,
    message: envelope.message,
    details: envelope.details ?? null,
    requestId:
      envelope.requestId ??
      (envelope as ApiErrorShape & { request_id?: string }).request_id ??
      undefined,
    retryAfter,
  });
}

export interface ApiRequestOptions {
  method?: "GET" | "POST" | "DELETE";
  body?: unknown;
  signal?: AbortSignal;
  timeoutMs?: number;
  /** Internal guard: prevents a second refresh/retry after a refreshed 401. */
  skipAuthRetry?: boolean;
}

export async function apiFetch<T>(
  path: string,
  options: ApiRequestOptions = {},
): Promise<T> {
  const controller = new AbortController();
  const timeout = setTimeout(
    () => controller.abort(),
    options.timeoutMs ?? DEFAULT_TIMEOUT_MS,
  );
  const forwardAbort = () => controller.abort();
  options.signal?.addEventListener("abort", forwardAbort, { once: true });

  const send = async (skipAuthRetry: boolean): Promise<T> => {
    const token = await tokenProvider();
    const headers = new Headers({ Accept: "application/json" });
    if (token) headers.set("Authorization", `Bearer ${token}`);
    const isForm = options.body instanceof FormData;
    if (options.body !== undefined && !isForm)
      headers.set("Content-Type", "application/json");

    let response: Response;
    try {
      response = await fetch(`${BASE_URL}${path}`, {
        method: options.method ?? "GET",
        headers,
        body:
          options.body === undefined
            ? undefined
            : isForm
              ? (options.body as FormData)
              : JSON.stringify(options.body),
        signal: controller.signal,
      });
    } catch (error) {
      if (controller.signal.aborted) throw error;
      throw decodeError(0, null);
    }

    if (response.status === 401 && !skipAuthRetry && refreshProvider) {
      const refreshed = await refreshProvider();
      if (refreshed) return send(true);
      // Fall through: the final 401 path signs the user out exactly once.
    }

    const text = await response.text();
    const body: unknown = text ? JSON.parse(text) : null;
    if (!response.ok) {
      if (response.status === 401) unauthorizedHandler();
      throw decodeError(
        response.status,
        body,
        retryAfterOf(response.headers.get("Retry-After")),
      );
    }
    return body as T;
  };

  try {
    return await send(options.skipAuthRetry ?? false);
  } finally {
    clearTimeout(timeout);
    options.signal?.removeEventListener("abort", forwardAbort);
  }
}

export const API_PREFIX = "/api/v1";
