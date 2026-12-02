import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiFetch, configureApi } from "@/services/api/client";

afterEach(() => {
  vi.restoreAllMocks();
  configureApi({
    getAccessToken: async () => null,
    onUnauthorized: () => undefined,
  });
});

describe("apiFetch", () => {
  it("attaches the bearer token and parses a typed response", async () => {
    configureApi({ getAccessToken: async () => "token-123" });
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      text: async () => JSON.stringify({ status: "ok" }),
      headers: new Headers(),
    });
    vi.stubGlobal("fetch", fetchMock);

    const result = await apiFetch<{ status: string }>("/health");

    expect(result).toEqual({ status: "ok" });
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit;
    expect((init.headers as Headers).get("Authorization")).toBe(
      "Bearer token-123",
    );
  });

  it("maps the standard error envelope and calls the 401 handler", async () => {
    const onUnauthorized = vi.fn();
    configureApi({ getAccessToken: async () => "expired", onUnauthorized });
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        status: 401,
        text: async () =>
          JSON.stringify({
            error: {
              code: "token_expired",
              message: "The authentication token has expired.",
              details: null,
              request_id: "r-1",
            },
          }),
        headers: new Headers({ "Retry-After": "5" }),
      }),
    );

    await expect(apiFetch("/api/v1/documents")).rejects.toMatchObject({
      status: 401,
      code: "token_expired",
      message: "The authentication token has expired.",
      requestId: "r-1",
    } satisfies Partial<ApiError>);
    expect(onUnauthorized).toHaveBeenCalledOnce();
  });

  it("maps network failures to a safe error", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new TypeError("Failed to fetch")),
    );
    await expect(apiFetch("/health")).rejects.toMatchObject({
      code: "network_error",
      status: 0,
    });
  });

  it("parses Retry-After on provider failures", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        status: 503,
        text: async () =>
          JSON.stringify({
            error: {
              code: "generation_unavailable",
              message: "Unavailable.",
              details: null,
            },
          }),
        headers: new Headers({ "Retry-After": "5" }),
      }),
    );
    await expect(
      apiFetch("/api/v1/answers", { method: "POST", body: { question: "q" } }),
    ).rejects.toMatchObject({ code: "generation_unavailable", retryAfter: 5 });
  });
});

describe("401 refresh-once retry", () => {
  it("refreshes once, retries with the new token, and never loops", async () => {
    const refresh = vi.fn().mockResolvedValue(true);
    const onUnauthorized = vi.fn();
    configureApi({
      getAccessToken: vi
        .fn()
        .mockResolvedValueOnce("expired")
        .mockResolvedValueOnce("refreshed"),
      refreshToken: refresh,
      onUnauthorized,
    });
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({
        ok: false,
        status: 401,
        text: async () =>
          JSON.stringify({
            error: {
              code: "token_expired",
              message: "Expired.",
              details: null,
            },
          }),
        headers: new Headers(),
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        text: async () => JSON.stringify({ ok: true }),
        headers: new Headers(),
      });
    vi.stubGlobal("fetch", fetchMock);

    await expect(apiFetch("/api/v1/documents")).resolves.toEqual({ ok: true });
    expect(refresh).toHaveBeenCalledOnce();
    expect(fetchMock).toHaveBeenCalledTimes(2);
    const secondInit = fetchMock.mock.calls[1]?.[1] as RequestInit;
    expect((secondInit.headers as Headers).get("Authorization")).toBe(
      "Bearer refreshed",
    );
    expect(onUnauthorized).not.toHaveBeenCalled();
  });

  it("signs out when refresh fails and does not retry", async () => {
    const onUnauthorized = vi.fn();
    configureApi({
      getAccessToken: async () => "expired",
      refreshToken: async () => false,
      onUnauthorized,
    });
    const fetchMock = vi.fn().mockResolvedValue({
      ok: false,
      status: 401,
      text: async () =>
        JSON.stringify({
          error: { code: "unauthorized", message: "Required.", details: null },
        }),
      headers: new Headers(),
    });
    vi.stubGlobal("fetch", fetchMock);

    await expect(apiFetch("/api/v1/documents")).rejects.toMatchObject({
      status: 401,
    });
    expect(fetchMock).toHaveBeenCalledOnce();
    expect(onUnauthorized).toHaveBeenCalledOnce();
  });
});
