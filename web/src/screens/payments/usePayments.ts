import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, call } from "../../api/client";
import type { ApiError } from "../../api/errors";
import type { components, paths } from "../../api/schema";

export type PaymentSettings = components["schemas"]["PaymentSettingsOut"];
export type InvoicePayments = components["schemas"]["InvoicePaymentsOut"];
export type Payment = components["schemas"]["PaymentOut"];
export type PaymentIn = components["schemas"]["PaymentIn"];
export type Receivables = components["schemas"]["ReceivablesOut"];
export type OpenInvoices = components["schemas"]["OpenInvoicesOut"];

/**
 * Payments received, money owed, and the UPI and bank settings (#599, #990, docs/PAYMENTS.md). Everything here hides itself while the
 * server's switch `payments.enabled` is off: the settings read says `enabled: false` and every other route is a 404.
 * The server works out every figure; the page shows its strings.
 */
export const paymentSettingsKey = (businessId: string) => ["b", businessId, "payments", "settings"];

export function usePaymentSettings(businessId: string | undefined, allowed = true) {
  return useQuery<PaymentSettings, ApiError>({
    queryKey: paymentSettingsKey(businessId ?? ""),
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/payments/settings", { params: { path: { business_id: businessId! } } })),
    enabled: Boolean(businessId && allowed),
    staleTime: 5 * 60_000,
    retry: false,
  });
}

/** True only once the server has said payments are on for this business. Loading, an error or a 404 all mean off. */
export function usePaymentsOn(businessId: string | undefined, allowed = true): boolean {
  return usePaymentSettings(businessId, allowed).data?.enabled === true;
}

const invoiceKey = (businessId: string, documentId: string) => ["b", businessId, "document", documentId, "payments"];

export function useInvoicePayments(businessId: string, documentId: string, enabled: boolean) {
  return useQuery<InvoicePayments, ApiError>({
    queryKey: invoiceKey(businessId, documentId),
    queryFn: () =>
      call(() =>
        api.GET("/api/v1/b/{business_id}/documents/{document_id}/payments", { params: { path: { business_id: businessId, document_id: documentId } } }),
      ),
    enabled: Boolean(businessId && documentId && enabled),
  });
}

function useRefresh(businessId: string, documentId: string) {
  const queryClient = useQueryClient();
  return (state: InvoicePayments) => {
    queryClient.setQueryData(invoiceKey(businessId, documentId), state);
    queryClient.invalidateQueries({ queryKey: ["b", businessId, "receivables"] });
    queryClient.invalidateQueries({ queryKey: ["b", businessId, "drafts"] }); // the issued list (its payment column)
  };
}

/** Records a payment. One key per form fill, so a retry or a double tap records one payment. */
export function useRecordPayment(businessId: string, documentId: string, key: () => string, onDone: () => void, onRefused?: () => void) {
  const refresh = useRefresh(businessId, documentId);
  return useMutation<InvoicePayments, ApiError, PaymentIn>({
    mutationFn: (body) =>
      call(() =>
        api.POST("/api/v1/b/{business_id}/documents/{document_id}/payments", {
          params: { path: { business_id: businessId, document_id: documentId }, header: { "Idempotency-Key": key() } },
          body,
        }),
      ),
    onSuccess: (state) => {
      refresh(state);
      onDone();
    },
    // The server answered and refused (a 4xx): nothing was saved, so the next try is a new request with a new key.
    // Keeping the key would make an edited retry an idempotency_mismatch. Network failures keep it (outcome unknown).
    onError: (e) => {
      if (e.status >= 400 && e.status < 500) onRefused?.();
    },
  });
}

export function useRemovePayment(businessId: string, documentId: string, key: () => string, onDone: () => void, onRefused?: () => void) {
  const refresh = useRefresh(businessId, documentId);
  return useMutation<InvoicePayments, ApiError, { paymentId: string; reason: string }>({
    mutationFn: ({ paymentId, reason }) =>
      call(() =>
        api.POST("/api/v1/b/{business_id}/payments/{payment_id}/remove", {
          params: { path: { business_id: businessId, payment_id: paymentId }, header: { "Idempotency-Key": key() } },
          body: { reason },
        }),
      ),
    onSuccess: (state) => {
      refresh(state);
      onDone();
    },
    // The server answered and refused (a 4xx): nothing was saved, so the next try is a new request with a new key.
    // Keeping the key would make an edited retry an idempotency_mismatch. Network failures keep it (outcome unknown).
    onError: (e) => {
      if (e.status >= 400 && e.status < 500) onRefused?.();
    },
  });
}

type OwedQuery = NonNullable<paths["/api/v1/b/{business_id}/receivables"]["get"]["parameters"]["query"]>;

export function useReceivables(businessId: string, { page, per, sort }: { page: number; per: number; sort: OwedQuery["sort"] }, enabled: boolean) {
  return useQuery<Receivables, ApiError>({
    queryKey: ["b", businessId, "receivables", "list", { page, per, sort }],
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/receivables", { params: { path: { business_id: businessId }, query: { sort, limit: per, offset: page * per } } })),
    placeholderData: keepPreviousData,
    enabled: Boolean(businessId && enabled),
  });
}

/** One customer's open invoices, or cash sales' when `customerId` is "cash". */
export function useOpenInvoices(businessId: string, customerId: string, enabled: boolean) {
  const query = customerId === "cash" ? { cash: true } : { customer_id: customerId };
  return useQuery<OpenInvoices, ApiError>({
    queryKey: ["b", businessId, "receivables", "customer", customerId],
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/receivables/invoices", { params: { path: { business_id: businessId }, query } })),
    enabled: Boolean(businessId && customerId && enabled),
  });
}

export function useSavePaymentSettings(businessId: string, onDone: () => void) {
  const queryClient = useQueryClient();
  return useMutation<PaymentSettings, ApiError, { upi_id: string; upi_name: string; version: number }>({
    mutationFn: (body) => call(() => api.PUT("/api/v1/b/{business_id}/payments/settings", { params: { path: { business_id: businessId } }, body })),
    onSuccess: (saved) => {
      queryClient.setQueryData(paymentSettingsKey(businessId), saved);
      onDone();
    },
  });
}

export type BankAccount = components["schemas"]["BankAccountOut"];
export type BankAccountIn = components["schemas"]["BankAccountIn"];

/** One bank account per business for now (#990). The server keeps a list, each with its place on the invoice. */
const FIRST = 1;

export function useSaveBankAccount(businessId: string, onDone: () => void) {
  const queryClient = useQueryClient();
  return useMutation<PaymentSettings, ApiError, BankAccountIn>({
    mutationFn: (body) =>
      call(() => api.PUT("/api/v1/b/{business_id}/payments/bank-accounts/{position}", { params: { path: { business_id: businessId, position: FIRST } }, body })),
    onSuccess: (saved) => {
      queryClient.setQueryData(paymentSettingsKey(businessId), saved);
      onDone();
    },
  });
}

export function useRemoveBankAccount(businessId: string, onDone: () => void) {
  const queryClient = useQueryClient();
  return useMutation<PaymentSettings, ApiError, number>({
    mutationFn: (version) =>
      call(() =>
        api.DELETE("/api/v1/b/{business_id}/payments/bank-accounts/{position}", { params: { path: { business_id: businessId, position: FIRST }, query: { version } } }),
      ),
    onSuccess: (saved) => {
      queryClient.setQueryData(paymentSettingsKey(businessId), saved);
      onDone();
    },
  });
}

export const STATUS_CHIP: Record<string, { label: string; tone: string }> = {
  paid: { label: "Paid", tone: "chip-ok" },
  part_paid: { label: "Part paid", tone: "chip-warn" },
  unpaid: { label: "Unpaid", tone: "" },
  overdue: { label: "Overdue", tone: "chip-bad" },
  overpaid: { label: "Paid extra", tone: "chip-info" },
  cancelled: { label: "Cancelled", tone: "chip-bad" },
};
