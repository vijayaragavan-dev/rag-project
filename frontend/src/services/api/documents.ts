import { apiFetch, API_PREFIX } from "./client";
import type { DocumentList, DownloadUrlResponse, UserDto } from "@/types/api";

export interface ListDocumentsParams {
  limit?: number;
  offset?: number;
  status?: "pending" | "processing" | "ready" | "failed";
  signal?: AbortSignal;
}

export const documentsApi = {
  upload(file: File, signal?: AbortSignal): Promise<UserDto> {
    const form = new FormData();
    form.append("file", file);
    return apiFetch<UserDto>(`${API_PREFIX}/documents`, {
      method: "POST",
      body: form,
      signal,
      timeoutMs: 60_000,
    });
  },

  list(params: ListDocumentsParams = {}): Promise<DocumentList> {
    const query = new URLSearchParams();
    if (params.limit !== undefined) query.set("limit", String(params.limit));
    if (params.offset !== undefined) query.set("offset", String(params.offset));
    if (params.status) query.set("status", params.status);
    const suffix = query.size ? `?${query.toString()}` : "";
    return apiFetch<DocumentList>(`${API_PREFIX}/documents${suffix}`, {
      signal: params.signal,
    });
  },

  get(id: string, signal?: AbortSignal): Promise<UserDto> {
    return apiFetch<UserDto>(
      `${API_PREFIX}/documents/${encodeURIComponent(id)}`,
      { signal },
    );
  },

  remove(id: string): Promise<void> {
    return apiFetch<void>(`${API_PREFIX}/documents/${encodeURIComponent(id)}`, {
      method: "DELETE",
    });
  },

  retry(id: string): Promise<UserDto> {
    return apiFetch<UserDto>(
      `${API_PREFIX}/documents/${encodeURIComponent(id)}/retry`,
      {
        method: "POST",
      },
    );
  },

  downloadUrl(id: string): Promise<DownloadUrlResponse> {
    return apiFetch<DownloadUrlResponse>(
      `${API_PREFIX}/documents/${encodeURIComponent(id)}/download-url`,
    );
  },
};
