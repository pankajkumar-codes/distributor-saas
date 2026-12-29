import { queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, call } from "../../api/client";
import type { ApiError } from "../../api/errors";
import { perFile } from "../../api/fewAtOnce";
import type { components } from "../../api/schema";
import { useFormKey } from "../../kit/formKey";
import { runKey } from "./useHeldRows";
import { uploadsKey } from "./useUpload";

export type ConfirmCheck = components["schemas"]["ConfirmCheckOut"];
export type Confirmed = components["schemas"]["ConfirmedOut"];
export type ChangedChoice = "accept" | "skip";

const PAGE = 200;

/** GET /runs/{id}/confirm-check: what stops this file going into the returns, in the server's words. Read-only. */
export const confirmCheckQuery = (businessId: string, runId: string) =>
  queryOptions<ConfirmCheck, ApiError>({
    queryKey: [...runKey(businessId, runId), "confirm-check"],
    queryFn: () => perFile(() => call(() => api.GET("/api/v1/b/{business_id}/runs/{run_id}/confirm-check", { params: { path: { business_id: businessId, run_id: runId } } }))),
  });

export function useConfirmCheck(businessId: string, runId: string, enabled: boolean) {
  return useQuery({ ...confirmCheckQuery(businessId, runId), enabled: enabled && Boolean(businessId && runId) });
}

/** The ids of the rows that differ from an earlier confirmed file; each needs `accept` or `skip` at confirm. */
async function changedRowIds(businessId: string, runId: string): Promise<string[]> {
  const ids: string[] = [];
  for (let offset = 0; ; offset += PAGE) {
    const page = await call(() =>
      api.GET("/api/v1/b/{business_id}/runs/{run_id}/rows", {
        params: { path: { business_id: businessId, run_id: runId }, query: { status: "changed", limit: PAGE, offset } },
      }),
    );
    ids.push(...page.rows.map((r) => r.row_id));
    if (!page.has_more) return ids;
  }
}

/**
 * POST /runs/{id}/confirm: write the file's included rows into the returns, all or nothing. One key per run, kept
 * across a retry, so a lost answer never adds the rows twice; a fresh key only when the server says the request differs.
 */
export function useConfirmRun(businessId: string, runId: string) {
  const queryClient = useQueryClient();
  const key = useFormKey(`confirm-run:${businessId}:${runId}`);
  return useMutation<Confirmed, ApiError, { changed: number; choice: ChangedChoice }>({
    mutationFn: async ({ changed, choice }) => {
      const ids = changed > 0 ? await changedRowIds(businessId, runId) : [];
      return call(() =>
        api.POST("/api/v1/b/{business_id}/runs/{run_id}/confirm", {
          params: { path: { business_id: businessId, run_id: runId }, header: { "Idempotency-Key": key.current() } },
          body: { changed: ids.map((row_id) => ({ row_id, choice })) },
        }),
      );
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: runKey(businessId, runId) });
      void queryClient.invalidateQueries({ queryKey: uploadsKey(businessId) });
      void queryClient.invalidateQueries({ queryKey: ["b", businessId, "returns"] });
      void queryClient.invalidateQueries({ queryKey: ["b", businessId, "return"] });
    },
    onError: (e) => {
      if (e.code === "idempotency_mismatch") key.reset();
      // The file changed under us (a row decided elsewhere, a blocker appeared): read the check again.
      if (e.code === "confirm_blocked" || e.code === "changes_undecided") void queryClient.invalidateQueries({ queryKey: [...runKey(businessId, runId), "confirm-check"] });
    },
  });
}

/**
 * The file's HSN codes are too short only because last year's turnover band is not set (#937): the longer rule applies
 * until it is. The answer is in Settings, not in the file.
 */
export const needsBand = (c: ConfirmCheck) => c.blockers.some((b) => b.code === "hsn_too_short") && c.notes.some((n) => n.code === "hsn_band_missing");
export const bandPath = (businessId: string) => `/b/${businessId}/settings#last-year-band`;
