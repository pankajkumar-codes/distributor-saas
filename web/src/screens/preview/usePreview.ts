import { useQuery } from "@tanstack/react-query";

import { api, call } from "../../api/client";
import type { ApiError } from "../../api/errors";
import type { components } from "../../api/schema";

export type FilePreview = components["schemas"]["FilePreviewOut"];
/** Which stored file to look at: an uploaded file, a file sent to Purchases, a confirmed purchase bill, or an invoice read by AI. */
export type Source = { of: "upload" | "purchase-file" | "purchase-invoice" | "own-ai-file"; id: string };

/** GET …/preview: how the file can be shown, and a link to it that is good for a minute. */
export function askPreview(businessId: string, { of, id }: Source): Promise<FilePreview> {
  switch (of) {
    case "upload":
      return call(() => api.GET("/api/v1/b/{business_id}/uploads/{upload_id}/preview", { params: { path: { business_id: businessId, upload_id: id } } }));
    case "purchase-file":
      return call(() => api.GET("/api/v1/b/{business_id}/purchase-files/{file_id}/preview", { params: { path: { business_id: businessId, file_id: id } } }));
    case "purchase-invoice":
      return call(() => api.GET("/api/v1/b/{business_id}/purchase-invoices/{review_id}/preview", { params: { path: { business_id: businessId, review_id: id } } }));
    case "own-ai-file":
      return call(() => api.GET("/api/v1/b/{business_id}/own-ai-files/{file_id}/preview", { params: { path: { business_id: businessId, file_id: id } } }));
  }
}

/** The file itself, fetched while its link still works, so turning a page or zooming never needs the link again. */
export function usePreview(businessId: string, source: Source) {
  return useQuery<{ info: FilePreview; bytes: ArrayBuffer | null }, ApiError | Error>({
    queryKey: ["b", businessId, "preview", source.of, source.id],
    queryFn: async () => {
      const info = await askPreview(businessId, source);
      if (!info.url || (info.kind !== "pdf" && info.kind !== "image")) return { info, bytes: null };
      const answer = await fetch(info.url);
      if (!answer.ok) throw new Error("The file didn't load.");
      return { info, bytes: await answer.arrayBuffer() };
    },
    staleTime: Infinity,
    gcTime: 60_000, // a file can be 20 MB: not kept long after the pop-up closes
    retry: 1,
  });
}
