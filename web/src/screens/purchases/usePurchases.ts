import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";

import { api, call } from "../../api/client";
import type { ApiError } from "../../api/errors";
import { uploadTo } from "../../api/upload";
import { pollDelay } from "../../api/useJob";
import type { components, paths } from "../../api/schema";

export type PurchaseFile = components["schemas"]["PurchaseFileOut"];
export type Draft = components["schemas"]["PurchaseDraftOut"];
export type ConfirmIn = components["schemas"]["PurchaseConfirmIn"];
export type Confirmed = components["schemas"]["PurchaseConfirmedOut"];
/** D-129, D-226: the three sections of Purchase invoices. */
export type Purpose = "resale" | "business_use" | "marketplace_fees";
export const PURPOSES: Purpose[] = ["resale", "business_use", "marketplace_fees"];
export const PURPOSE_NAME: Record<Purpose, string> = {
  resale: "Goods I'll sell",
  business_use: "Setup and business use",
  marketplace_fees: "Marketplace fees",
};
/** The Purchase invoices page opened at a section (the first one needs no `?section=`). */
export const sectionPath = (businessId: string, p: Purpose) => `/b/${businessId}/purchases${p === "resale" ? "" : `?section=${p}`}`;

export const purchasesKey = (businessId: string) => ["b", businessId, "purchases"];
const POLL_GIVE_UP_MS = 10 * 60 * 1000;
export const fileSettled = (f: PurchaseFile | undefined) => f?.status === "read" || f?.status === "rejected";

/** The business's own profile: the type it chose (or not yet) and the version a change must quote. */
export function useProfile(businessId: string) {
  return useQuery<components["schemas"]["ProfileOut"], ApiError>({
    queryKey: ["b", businessId, "profile"],
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/profile", { params: { path: { business_id: businessId } } })),
    enabled: Boolean(businessId),
  });
}

/** The recent purchase files, newest first; while one is still being read the list looks again every few seconds. */
export function usePurchaseFiles(businessId: string, purpose: Purpose, enabled = true) {
  return useQuery<PurchaseFile[], ApiError>({
    queryKey: [...purchasesKey(businessId), "files", purpose],
    queryFn: async () => (await call(() => api.GET("/api/v1/b/{business_id}/purchase-files", { params: { path: { business_id: businessId }, query: { purpose } } }))).files,
    enabled: enabled && Boolean(businessId),
    refetchInterval: (q) =>
      q.state.data?.some((f) => !fileSettled(f) && Date.now() - Date.parse(f.created_at) < POLL_GIVE_UP_MS) ? pollDelay(2) : false,
  });
}

/** Drafts still waiting for the business to confirm or discard them, in one section. */
export function useOpenDrafts(businessId: string, purpose: Purpose, enabled = true) {
  return useQuery<Draft[], ApiError>({
    queryKey: [...purchasesKey(businessId), "drafts", purpose],
    queryFn: async () =>
      (await call(() => api.GET("/api/v1/b/{business_id}/purchase-drafts", { params: { path: { business_id: businessId }, query: { open_only: true, purpose, limit: 100 } } }))).drafts,
    enabled: enabled && Boolean(businessId),
  });
}

type ConfirmedQuery = NonNullable<paths["/api/v1/b/{business_id}/purchase-invoices"]["get"]["parameters"]["query"]>;

/** One page of a section's confirmed bills, newest bill date first unless sorted. */
export function useConfirmedPurchases(businessId: string, purpose: Purpose, { page, per, sort }: { page: number; per: number; sort: ConfirmedQuery["sort"] }) {
  return useQuery<components["schemas"]["PurchaseConfirmedListOut"], ApiError>({
    queryKey: [...purchasesKey(businessId), "confirmed", purpose, { page, per, sort }],
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/purchase-invoices", { params: { path: { business_id: businessId }, query: { purpose, sort, limit: per, offset: page * per } } })),
    placeholderData: (previous, query) => (query?.queryKey[4] === purpose ? previous : undefined), // never the other section's bills
    enabled: Boolean(businessId),
  });
}

export function useDraft(businessId: string, draftId: string) {
  return useQuery<Draft, ApiError>({
    queryKey: [...purchasesKey(businessId), "draft", draftId],
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/purchase-drafts/{draft_id}", { params: { path: { business_id: businessId, draft_id: draftId } } })),
    enabled: Boolean(businessId && draftId),
  });
}

/** Start, send to storage, complete. One Idempotency-Key per chosen file; a failed send rotates it. */
export function useSendPurchaseFiles(businessId: string, purpose: Purpose) {
  const queryClient = useQueryClient();
  const send = async (file: File) => {
    const started = await call(() =>
      api.POST("/api/v1/b/{business_id}/purchase-files", {
        params: { path: { business_id: businessId }, header: { "Idempotency-Key": crypto.randomUUID() } },
        body: { file_name: file.name, size_bytes: file.size, purpose },
      }),
    );
    await uploadTo(started.upload, file);
    await call(() =>
      api.POST("/api/v1/b/{business_id}/purchase-files/{file_id}/complete", { params: { path: { business_id: businessId, file_id: started.file_id } } }),
    );
  };
  // One after the other, so a phone's connection carries one file at a time; one that fails doesn't stop the rest.
  return useMutation<{ name: string; error: ApiError }[], ApiError, File[]>({
    mutationFn: async (files) => {
      const failed: { name: string; error: ApiError }[] = [];
      for (const file of files) await send(file).catch((error: ApiError) => failed.push({ name: file.name, error }));
      return failed;
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: purchasesKey(businessId) }),
  });
}

/** One Idempotency-Key per confirm attempt: a retry after a dropped answer returns the first result. An answer from the
 * server (an error too) ends the attempt, so a corrected form is a new request with a new key. */
export function useConfirmDraft(businessId: string, draftId: string) {
  const queryClient = useQueryClient();
  const key = useRef(crypto.randomUUID());
  return useMutation<Confirmed, ApiError, ConfirmIn>({
    mutationFn: (body) =>
      call(() =>
        api.POST("/api/v1/b/{business_id}/purchase-drafts/{draft_id}/confirm", {
          params: { path: { business_id: businessId, draft_id: draftId }, header: { "Idempotency-Key": key.current } },
          body,
        }),
      ),
    onSuccess: () => {
      key.current = crypto.randomUUID();
      queryClient.invalidateQueries({ queryKey: purchasesKey(businessId) });
    },
    onError: (e) => {
      if (e.status !== 0) key.current = crypto.randomUUID();
    },
  });
}

/** #954: bills not confirmed yet, moved to another section. All or none; the server says which one stopped it. */
export function useMovePurchaseFiles(businessId: string) {
  const queryClient = useQueryClient();
  return useMutation<unknown, ApiError, { fileIds: string[]; purpose: Purpose }>({
    mutationFn: ({ fileIds, purpose }) =>
      call(() => api.POST("/api/v1/b/{business_id}/purchase-files/move", { params: { path: { business_id: businessId } }, body: { file_ids: fileIds, purpose } })),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: purchasesKey(businessId) }),
  });
}

export function useDiscardDraft(businessId: string, draftId: string) {
  const queryClient = useQueryClient();
  return useMutation<unknown, ApiError, void>({
    mutationFn: () => call(() => api.POST("/api/v1/b/{business_id}/purchase-drafts/{draft_id}/discard", { params: { path: { business_id: businessId, draft_id: draftId } } })),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: purchasesKey(businessId) }),
  });
}

export async function codeAvailable(businessId: string, code: string): Promise<boolean> {
  const out = await call(() => api.GET("/api/v1/b/{business_id}/purchase-code-check", { params: { path: { business_id: businessId }, query: { code } } }));
  return out.available;
}

/** #645: has the business already confirmed this supplier's invoice? Asked once the head is typed; the confirm still refuses. */
export async function alreadyConfirmed(businessId: string, supplierGstin: string, docNumber: string, docDate: string): Promise<boolean> {
  const out = await call(() =>
    api.GET("/api/v1/b/{business_id}/purchase-duplicate-check", {
      params: { path: { business_id: businessId }, query: { supplier_gstin: supplierGstin, doc_number: docNumber, doc_date: docDate } },
    }),
  );
  return out.duplicate;
}

/** The business's active products (up to a page), for putting a line into one that exists. */
export function useActiveProducts(businessId: string, enabled = true) {
  return useQuery({
    queryKey: ["b", businessId, "products", "for-purchases"],
    queryFn: async () =>
      (await call(() => api.GET("/api/v1/b/{business_id}/products", { params: { path: { business_id: businessId }, query: { status: "active", limit: 100, offset: 0 } } }))).items,
    enabled: enabled && Boolean(businessId),
  });
}

export type PurchaseNote = components["schemas"]["PurchaseNoteOut"];
export type PurchaseNoteIn = components["schemas"]["PurchaseNoteIn"];

/** One confirmed purchase bill (#551): the page where the supplier's credit and debit notes are added. */
export function usePurchaseInvoice(businessId: string, reviewId: string) {
  return useQuery<Confirmed, ApiError>({
    queryKey: [...purchasesKey(businessId), "invoice", reviewId],
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/purchase-invoices/{review_id}", { params: { path: { business_id: businessId, review_id: reviewId } } })),
  });
}

export function usePurchaseNotes(businessId: string, reviewId: string) {
  return useQuery<PurchaseNote[], ApiError>({
    queryKey: [...purchasesKey(businessId), "notes", reviewId],
    queryFn: async () => (await call(() => api.GET("/api/v1/b/{business_id}/purchase-invoices/{review_id}/notes", { params: { path: { business_id: businessId, review_id: reviewId } } }))).notes,
  });
}

/** Adds a supplier's note. One Idempotency-Key per attempt, as the confirm does. */
export function useAddPurchaseNote(businessId: string, reviewId: string) {
  const queryClient = useQueryClient();
  const key = useRef(crypto.randomUUID());
  return useMutation<PurchaseNote, ApiError, PurchaseNoteIn>({
    mutationFn: (body) =>
      call(() =>
        api.POST("/api/v1/b/{business_id}/purchase-invoices/{review_id}/notes", {
          params: { path: { business_id: businessId, review_id: reviewId }, header: { "Idempotency-Key": key.current } },
          body,
        }),
      ),
    onSuccess: () => {
      key.current = crypto.randomUUID();
      queryClient.invalidateQueries({ queryKey: purchasesKey(businessId) });
    },
    onError: (e) => {
      if (e.status !== 0) key.current = crypto.randomUUID();
    },
  });
}

export type NoteWithoutBillIn = components["schemas"]["PurchaseNoteWithoutBillIn"];

/** Every supplier note, on a bill or not (#890), latest note date first. */
export function useSupplierNotes(businessId: string) {
  return useQuery<components["schemas"]["PurchaseNotesPageOut"], ApiError>({
    queryKey: [...purchasesKey(businessId), "all-notes"],
    queryFn: () =>
      call(() => api.GET("/api/v1/b/{business_id}/purchase-notes", { params: { path: { business_id: businessId }, query: { limit: 100, offset: 0 } } })),
    enabled: Boolean(businessId),
  });
}

/**
 * Records a supplier note whose bill isn't in Kartaa (#890), or, with a draft, an uploaded note file as a note. One
 * Idempotency-Key per attempt, as the confirm does.
 */
export function useAddNoteWithoutBill(businessId: string, draftId?: string) {
  const queryClient = useQueryClient();
  const key = useRef(crypto.randomUUID());
  return useMutation<PurchaseNote, ApiError, NoteWithoutBillIn>({
    mutationFn: (body) =>
      call(() =>
        draftId
          ? api.POST("/api/v1/b/{business_id}/purchase-drafts/{draft_id}/note", {
              params: { path: { business_id: businessId, draft_id: draftId }, header: { "Idempotency-Key": key.current } },
              body,
            })
          : api.POST("/api/v1/b/{business_id}/purchase-notes", {
              params: { path: { business_id: businessId }, header: { "Idempotency-Key": key.current } },
              body,
            }),
      ),
    onSuccess: () => {
      key.current = crypto.randomUUID();
      queryClient.invalidateQueries({ queryKey: purchasesKey(businessId) });
    },
    onError: (e) => {
      if (e.status !== 0) key.current = crypto.randomUUID();
    },
  });
}

/** #595: a draft read by the AI bill reader, or by the local demo's practice stand-in for it. */
export const readByAi = (reader: string) => reader.startsWith("ai_");
export const PRACTICE_READER = "ai_practice_v1";

/**
 * Why AI did not fill in a bill (#851), in the business's words. The server sends a fixed code; an unknown one gets the
 * general line. The code itself is shown too, so support can tell from a screenshot what went wrong.
 */
export function aiOutcomeText(code: string | null | undefined): string | null {
  if (!code) return null;
  const known: Record<string, string> = {
    switched_off: "Reading bills with AI is switched off, so AI didn't read this one.",
    not_configured: "Reading photos and scans with AI isn't set up yet, so AI didn't read this one.",
    file_kind_not_read: "AI can't read HEIC photos. Next time, take or save the photo as JPG.",
    too_many_pages: "This file has more pages than AI reads, so AI didn't read it.",
    monthly_reads_used: "This business has used this month's AI readings, so AI didn't read it.",
    daily_reads_used: "You've used today's AI readings, so AI didn't read it. Try again tomorrow.",
    platform_reads_used: "AI reading has reached today's limit, so AI didn't read it. Try again tomorrow.",
    nothing_read: "AI found no bill it could read in this file.",
  };
  const text = known[code] ?? "AI reading isn't working right now, so AI didn't read this bill.";
  return `${text} (Reason: ${code.replace(/^pdf_paid_reader_/, "")}.)`;
}
