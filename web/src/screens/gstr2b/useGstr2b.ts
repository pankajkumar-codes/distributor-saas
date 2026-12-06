import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";

import { api, call } from "../../api/client";
import type { ApiError } from "../../api/errors";
import { uploadTo } from "../../api/upload";
import { pollDelay } from "../../api/useJob";
import type { components } from "../../api/schema";

export type Overview = components["schemas"]["Gstr2bOverviewOut"];
export type G2bFile = components["schemas"]["Gstr2bFileOut"];
export type Report = components["schemas"]["Gstr2bReportOut"];
export type Result = components["schemas"]["Gstr2bResultOut"];
export type Bill = components["schemas"]["Gstr2bBillOut"];

export const gstr2bKey = (businessId: string) => ["b", businessId, "gstr2b"];
const POLL_GIVE_UP_MS = 10 * 60 * 1000;
const settled = (f: G2bFile) => f.status === "read" || f.status === "rejected";

/**
 * The periods uploaded and the latest uploads (#597). The server answers 404 while the switch
 * `purchases.gstr2b.enabled` is off: callers treat that as "not available" and hide the feature.
 * While an upload is still being read it looks again every few seconds.
 */
export function useGstr2bOverview(businessId: string, enabled = true) {
  return useQuery<Overview, ApiError>({
    queryKey: [...gstr2bKey(businessId), "overview"],
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/gstr2b", { params: { path: { business_id: businessId } } })),
    enabled: enabled && Boolean(businessId),
    retry: (count, e) => e.status !== 404 && count < 2,
    refetchInterval: (q) =>
      q.state.data?.files.some((f) => !settled(f) && Date.now() - Date.parse(f.created_at) < POLL_GIVE_UP_MS) ? pollDelay(2) : false,
  });
}

/** Whether GSTR-2B matching is switched on for this business (the server decides; a 404 is "off"). */
export function useGstr2bAvailable(businessId: string, enabled = true): boolean {
  const q = useGstr2bOverview(businessId, enabled);
  return q.isSuccess;
}

export function useGstr2bReport(businessId: string, period: string | null) {
  return useQuery<Report, ApiError>({
    queryKey: [...gstr2bKey(businessId), "period", period],
    queryFn: () =>
      call(() => api.GET("/api/v1/b/{business_id}/gstr2b/periods/{period}", { params: { path: { business_id: businessId, period: period ?? "" } } })),
    enabled: Boolean(businessId && period),
  });
}

/** Start, send to storage, complete. One Idempotency-Key per chosen file; a failed send rotates it. */
export function useSendGstr2b(businessId: string) {
  const queryClient = useQueryClient();
  const key = useRef(crypto.randomUUID());
  return useMutation<string, ApiError, File>({
    mutationFn: async (file) => {
      const started = await call(() =>
        api.POST("/api/v1/b/{business_id}/gstr2b/files", {
          params: { path: { business_id: businessId }, header: { "Idempotency-Key": key.current } },
          body: { file_name: file.name, size_bytes: file.size },
        }),
      );
      try {
        await uploadTo(started.upload, file);
      } catch (e) {
        key.current = crypto.randomUUID();
        throw e;
      }
      await call(() =>
        api.POST("/api/v1/b/{business_id}/gstr2b/files/{file_id}/complete", { params: { path: { business_id: businessId, file_id: started.file_id } } }),
      );
      return started.file_id;
    },
    onSuccess: () => {
      key.current = crypto.randomUUID();
      queryClient.invalidateQueries({ queryKey: gstr2bKey(businessId) });
    },
  });
}
