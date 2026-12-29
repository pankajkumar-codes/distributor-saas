import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";

import { api, call } from "../../api/client";
import type { ApiError } from "../../api/errors";
import { uploadTo } from "../../api/upload";
import { pollDelay } from "../../api/useJob";
import type { components } from "../../api/schema";

/** #732: the seller's own sales invoices made outside Kartaa, read by AI and checked one by one. */
export type AiFile = components["schemas"]["OwnAiFileOut"];
export type AiDraft = components["schemas"]["OwnAiDraftOut"];
export type InvoiceIn = components["schemas"]["OwnAiInvoiceIn"];
export type CheckOut = components["schemas"]["OwnAiCheckOut"];
export type Finding = components["schemas"]["OwnAiFindingOut"];
export type Confirmed = components["schemas"]["OwnAiConfirmedOut"];

export const ownAiKey = (businessId: string) => ["b", businessId, "own-ai"];
const POLL_GIVE_UP_MS = 10 * 60 * 1000;
export const fileSettled = (f: AiFile | undefined) => f?.status === "read" || f?.status === "rejected";
export const PRACTICE_READER = "ai_practice_v1";
/** Drafts filled from a PDF's own text when AI did not read it (#867). */
export const TEXT_READER = "pdf_text_v1";

type Status = components["schemas"]["OwnAiStatusOut"];
const useStatus = <T,>(businessId: string, select: (s: Status) => T, enabled = true) =>
  useQuery<Status, ApiError, T>({
    queryKey: [...ownAiKey(businessId), "status"],
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/own-ai-status", { params: { path: { business_id: businessId } } })),
    enabled: enabled && Boolean(businessId),
    select,
  });

/** Whether AI reading of own invoices is switched on for this business (or the demo's practice reader is). */
export const useOwnAiStatus = (businessId: string) => useStatus(businessId, (s) => s.enabled);

/** How many more files the business may have read by AI this month (#957). */
export const useAiReadsLeft = (businessId: string, enabled: boolean) => useStatus(businessId, (s) => s.reads_left, enabled);

/** Recent files, newest first; while one is still being read the list looks again every few seconds. */
export function useAiFiles(businessId: string, enabled = true) {
  return useQuery<AiFile[], ApiError>({
    queryKey: [...ownAiKey(businessId), "files"],
    queryFn: async () => (await call(() => api.GET("/api/v1/b/{business_id}/own-ai-files", { params: { path: { business_id: businessId } } }))).files,
    enabled: enabled && Boolean(businessId),
    refetchInterval: (q) =>
      q.state.data?.some((f) => !fileSettled(f) && Date.now() - Date.parse(f.created_at) < POLL_GIVE_UP_MS) ? pollDelay(2) : false,
  });
}

/** Invoices still waiting for the seller to check. */
export function useOpenAiDrafts(businessId: string, enabled = true) {
  return useQuery<AiDraft[], ApiError>({
    queryKey: [...ownAiKey(businessId), "drafts"],
    queryFn: async () =>
      (await call(() => api.GET("/api/v1/b/{business_id}/own-ai-drafts", { params: { path: { business_id: businessId }, query: { open_only: true } } }))).drafts,
    enabled: enabled && Boolean(businessId),
  });
}

export function useAiDraft(businessId: string, draftId: string) {
  return useQuery<AiDraft, ApiError>({
    queryKey: [...ownAiKey(businessId), "draft", draftId],
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/own-ai-drafts/{draft_id}", { params: { path: { business_id: businessId, draft_id: draftId } } })),
    enabled: Boolean(businessId && draftId),
  });
}

/** Start, send to storage, complete. One Idempotency-Key per chosen file; a failed send rotates it. */
export function useSendAiFile(businessId: string) {
  const queryClient = useQueryClient();
  const key = useRef(crypto.randomUUID());
  return useMutation<string, ApiError, File>({
    mutationFn: async (file) => {
      const started = await call(() =>
        api.POST("/api/v1/b/{business_id}/own-ai-files", {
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
        api.POST("/api/v1/b/{business_id}/own-ai-files/{file_id}/complete", { params: { path: { business_id: businessId, file_id: started.file_id } } }),
      );
      return started.file_id;
    },
    onSuccess: () => {
      key.current = crypto.randomUUID();
      queryClient.invalidateQueries({ queryKey: ownAiKey(businessId) });
    },
  });
}

/** Read-only: what confirming these values would find. */
export function checkInvoice(businessId: string, draftId: string, body: InvoiceIn): Promise<CheckOut> {
  return call(() =>
    api.POST("/api/v1/b/{business_id}/own-ai-drafts/{draft_id}/check", { params: { path: { business_id: businessId, draft_id: draftId } }, body }),
  );
}

/** One Idempotency-Key per confirm attempt; an answer from the server ends the attempt. */
export function useConfirmAiDraft(businessId: string, draftId: string) {
  const queryClient = useQueryClient();
  const key = useRef(crypto.randomUUID());
  return useMutation<Confirmed, ApiError, InvoiceIn & { amounts_as_printed: boolean }>({
    mutationFn: (body) =>
      call(() =>
        api.POST("/api/v1/b/{business_id}/own-ai-drafts/{draft_id}/confirm", {
          params: { path: { business_id: businessId, draft_id: draftId }, header: { "Idempotency-Key": key.current } },
          body,
        }),
      ),
    onSuccess: () => {
      key.current = crypto.randomUUID();
      queryClient.invalidateQueries({ queryKey: ownAiKey(businessId) });
      queryClient.invalidateQueries({ queryKey: ["b", businessId, "uploads"] }); // the file it came in is in the returns now (#957)
    },
    onError: (e) => {
      if (e.status !== 0) key.current = crypto.randomUUID();
    },
  });
}

export function useSetAsideAiDraft(businessId: string, draftId: string) {
  const queryClient = useQueryClient();
  return useMutation<AiDraft, ApiError, void>({
    mutationFn: () =>
      call(() => api.POST("/api/v1/b/{business_id}/own-ai-drafts/{draft_id}/set-aside", { params: { path: { business_id: businessId, draft_id: draftId } } })),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ownAiKey(businessId) });
      queryClient.invalidateQueries({ queryKey: ["b", businessId, "uploads"] });
    },
  });
}
