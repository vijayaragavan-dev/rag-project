import { useCallback, useEffect, useRef, useState } from "react";
import { documentsApi } from "@/services/api/documents";
import { ApiError } from "@/services/api/client";
import type { DocumentList, UserDto } from "@/types/api";
import { isTerminalStatus } from "@/utils/format";

const POLL_INTERVAL_MS = 4000;
const MAX_POLLS = 30;

type StatusFilter = "pending" | "processing" | "ready" | "failed" | undefined;

export function useDocuments(
  status: StatusFilter,
  limit: number,
  offset: number,
) {
  const [data, setData] = useState<DocumentList>({
    items: [],
    total: 0,
    limit,
    offset,
  });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<ApiError | null>(null);
  const polls = useRef(0);
  const controller = useRef<AbortController | null>(null);

  const load = useCallback(async () => {
    controller.current?.abort();
    const next = new AbortController();
    controller.current = next;
    setLoading(true);
    try {
      const result = await documentsApi.list({
        status,
        limit,
        offset,
        signal: next.signal,
      });
      if (next.signal.aborted) return;
      setData(result);
      setError(null);
    } catch (caught) {
      if (next.signal.aborted) return;
      setError(
        caught instanceof ApiError
          ? caught
          : new ApiError({
              status: 0,
              code: "network_error",
              message: "Could not load documents.",
              details: null,
            }),
      );
    } finally {
      if (!next.signal.aborted) setLoading(false);
    }
  }, [status, limit, offset]);

  useEffect(() => {
    polls.current = 0;
    void load();
    return () => controller.current?.abort();
  }, [load]);

  useEffect(() => {
    const pending = data.items.some(
      (item: UserDto) => !isTerminalStatus(item.status),
    );
    if (!pending || document.hidden || polls.current >= MAX_POLLS) return;
    const timer = setTimeout(() => {
      polls.current += 1;
      void load();
    }, POLL_INTERVAL_MS);
    const onVisibility = () => {
      if (!document.hidden) void load();
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [data.items, load]);

  return { data, loading, error, reload: load, setData };
}
