import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, call } from "../../api/client";
import type { ApiError } from "../../api/errors";
import { uploadTo } from "../../api/upload";
import { settled, type Section, type Upload } from "./sections";

const POLL_FAST_MS = 10 * 60 * 1000;
const SLOW_POLL_MS = 30 * 1000; // after that the page still looks, less often, so it never shows "Reading" for a file that is done (#945)

export const uploadsKey = (businessId: string) => ["b", businessId, "uploads"];

// When this page first saw each file still being read. A file read again after an update (#935) can be weeks old, so its
// own age says nothing about how long the page has waited.
const firstSeen = new Map<string, number>();
const nextLook = (u: Upload): number | null => {
  if (settled(u)) {
    firstSeen.delete(u.id);
    return null;
  }
  if (!firstSeen.has(u.id)) firstSeen.set(u.id, Date.now());
  return Date.now() - firstSeen.get(u.id)! < POLL_FAST_MS ? 3000 : SLOW_POLL_MS;
};

/** How many files one list asks for: the server's most. A page offers older ones when a list is this full. */
export const LIST_LIMIT = 200;

/** The uploads of one section, newest first. */
export function useUploads(businessId: string, section: Section | null, enabled = true) {
  return useQuery<Upload[], ApiError>({
    queryKey: [...uploadsKey(businessId), "list", section],
    queryFn: async () =>
      (await call(() => api.GET("/api/v1/b/{business_id}/uploads", { params: { path: { business_id: businessId }, query: { section: section ?? undefined, limit: LIST_LIMIT } } }))).uploads,
    enabled: enabled && Boolean(businessId),
    // While a file in the list is still being read, look again every few seconds, so its answer appears on its own.
    // Only while the tab is showing, and every half minute once a file has sat unsettled for ten minutes.
    refetchInterval: (q) => {
      const waits = (q.state.data ?? []).map(nextLook).filter((ms): ms is number => ms !== null);
      return waits.length > 0 ? Math.min(...waits) : false;
    },
    refetchIntervalInBackground: false,
  });
}

/** Files older than the newest LIST_LIMIT of a section, one page at a time (#949). */
export function useOlderUploads(businessId: string, section: Section, page: number) {
  return useQuery<Upload[], ApiError>({
    queryKey: [...uploadsKey(businessId), "older", section, page],
    queryFn: async () =>
      (await call(() => api.GET("/api/v1/b/{business_id}/uploads", { params: { path: { business_id: businessId }, query: { section, limit: LIST_LIMIT, offset: LIST_LIMIT * page } } }))).uploads,
    enabled: page > 0,
  });
}

/** The seller says a file nothing could read is a non-GST invoice (#949). */
export function useMarkNonGst(businessId: string, uploadId: string) {
  const queryClient = useQueryClient();
  return useMutation<Upload, ApiError, void>({
    mutationFn: () => call(() => api.POST("/api/v1/b/{business_id}/uploads/{upload_id}/non-gst", { params: { path: { business_id: businessId, upload_id: uploadId } } })),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: uploadsKey(businessId) }),
  });
}

/**
 * One file: start, post it to storage, complete. The browser posts the file to the storage link the server gave, never
 * through the API. `key` is the idempotency key of the chosen file, so a retry never makes a second upload; a failed send
 * replaces it, because the link may have expired.
 */
export async function sendFile(businessId: string, section: Section, file: File, key: { current: string }): Promise<string> {
  const started = await call(() =>
    api.POST("/api/v1/b/{business_id}/uploads", {
      params: { path: { business_id: businessId }, header: { "Idempotency-Key": key.current } },
      body: { section, file_name: file.name, size_bytes: file.size },
    }),
  );
  try {
    await uploadTo(started.upload, file);
  } catch (e) {
    key.current = crypto.randomUUID();
    throw e;
  }
  await call(() => api.POST("/api/v1/b/{business_id}/uploads/{upload_id}/complete", { params: { path: { business_id: businessId, upload_id: started.upload_id } } }));
  return started.upload_id;
}
