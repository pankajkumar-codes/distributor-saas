import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api, call } from "../../api/client";
import type { ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { saveUrl } from "../invoices/useFinalize";

export type StockFileFilters = components["schemas"]["StockFileIn"];
type PdfStatus = components["schemas"]["StockPdfStatusOut"];

/** A ready PDF's link, the reason it couldn't be made, or still not ready after the wait. */
export type PdfOutcome = { url: string } | { failed: string } | { late: true };

const POLL_MS = 1500;
const WAIT_MS = 120_000; // a 1,000-product PDF takes about 15 seconds; past two minutes something is wrong

/** #989: the Excel file is made at once; the answer is a short-lived link, which the browser downloads. */
export function useStockExcel(businessId: string) {
  return useMutation<string, ApiError, StockFileFilters>({
    mutationFn: async (filters) => {
      const out = await call(() => api.POST("/api/v1/b/{business_id}/stock-file/excel", { params: { path: { business_id: businessId } }, body: filters }));
      saveUrl(out.url);
      return out.name;
    },
  });
}

/** #989: the PDF is made by the PDF maker in the background: start it, then read its state until it is ready. */
export function useStockPdf(businessId: string, alive: () => boolean) {
  const queryClient = useQueryClient();
  return useMutation<PdfOutcome, ApiError, StockFileFilters>({
    mutationFn: async (filters) => {
      const { job_id } = await call(() => api.POST("/api/v1/b/{business_id}/stock-file/pdf", { params: { path: { business_id: businessId } }, body: filters }));
      const started = Date.now();
      while (alive() && Date.now() - started < WAIT_MS) {
        await new Promise((r) => setTimeout(r, POLL_MS));
        const s = await queryClient.fetchQuery<PdfStatus, ApiError>({
          queryKey: ["b", businessId, "stock-file-pdf", job_id],
          staleTime: 0,
          queryFn: () =>
            call(() => api.GET("/api/v1/b/{business_id}/stock-file/pdf/{job_id}", { params: { path: { business_id: businessId, job_id } } })),
        });
        if (s.status === "ready" && s.url) {
          if (alive()) saveUrl(s.url);
          return { url: s.url };
        }
        if (s.status === "failed") return { failed: s.error_code ?? "render_failed" };
      }
      return { late: true };
    },
  });
}
