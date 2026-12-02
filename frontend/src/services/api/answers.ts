import { apiFetch, API_PREFIX } from "./client";
import type { AnswerResponse, RetrievalResponse } from "@/types/api";

export interface QuestionRequest {
  question: string;
  documentIds?: string[];
}

export const answersApi = {
  retrieve(
    payload: QuestionRequest,
    signal?: AbortSignal,
  ): Promise<RetrievalResponse> {
    return apiFetch<RetrievalResponse>(`${API_PREFIX}/retrieval`, {
      method: "POST",
      body: payload,
      signal,
      timeoutMs: 60_000,
    });
  },

  answer(
    payload: QuestionRequest,
    signal?: AbortSignal,
  ): Promise<AnswerResponse> {
    return apiFetch<AnswerResponse>(`${API_PREFIX}/answers`, {
      method: "POST",
      body: payload,
      signal,
      timeoutMs: 120_000,
    });
  },
};
