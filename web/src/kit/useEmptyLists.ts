import { useQueries } from "@tanstack/react-query";

import { api, call } from "../api/client";
import { canViewDocuments, canViewDrafts, type Viewer } from "../auth/roles";
import type { NavKey } from "./nav";

// The first row is enough to know whether there is one.
const ONE = { limit: 1 };
const has = async (rows: Promise<{ items: unknown[] } | { documents: unknown[] }>) => {
  const out = await rows;
  return ("items" in out ? out.items : out.documents).length > 0;
};

/**
 * The invoice screens with nothing in them, for a business that doesn't make invoices (#814): the menu leaves these out, and
 * keeps every list that still holds something. A list that is loading or can't be read stays. Asked only while invoicing is off.
 * Each key starts with its list's own, so what refreshes the list refreshes this.
 */
export function useEmptyLists(businessId: string | undefined, viewer: Viewer | undefined, off: boolean): Set<NavKey> {
  const params = { path: { business_id: businessId! } };
  const on = off && Boolean(businessId && viewer);
  const [issued, drafts, customers, products] = useQueries({
    queries: [
      {
        queryKey: ["b", businessId, "drafts", "documents", "any"],
        queryFn: () => has(call(() => api.GET("/api/v1/b/{business_id}/documents", { params: { ...params, query: ONE } }))),
        enabled: on && canViewDocuments(viewer!),
      },
      {
        queryKey: ["b", businessId, "drafts", "any"],
        queryFn: () => has(call(() => api.GET("/api/v1/b/{business_id}/drafts", { params: { ...params, query: { ...ONE, kind: "invoice" as const } } }))),
        enabled: on && canViewDrafts(viewer!),
      },
      {
        queryKey: ["b", businessId, "customers", "any"],
        queryFn: () => has(call(() => api.GET("/api/v1/b/{business_id}/customers", { params: { ...params, query: { ...ONE, status: "all" as const } } }))),
        enabled: on,
      },
      {
        queryKey: ["b", businessId, "products", "any"],
        queryFn: () => has(call(() => api.GET("/api/v1/b/{business_id}/products", { params: { ...params, query: { ...ONE, status: "all" as const } } }))),
        enabled: on,
      },
    ].map((q) => ({ ...q, retry: false, staleTime: 60_000 })),
  });
  const empty = new Set<NavKey>();
  if (issued.data === false) for (const key of ["issued", "receivables", "fileperiod"] as const) empty.add(key);
  if (drafts.data === false) empty.add("drafts");
  if (customers.data === false) empty.add("customers");
  if (products.data === false) empty.add("products");
  return empty;
}
