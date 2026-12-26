import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";

import { api, call } from "../../api/client";
import type { ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { canViewProducts } from "../../auth/roles";
import { useSupportView } from "../../kit/SupportView";

export type StockItem = components["schemas"]["StockItemOut"];
type Profile = components["schemas"]["ProfileOut"];

/**
 * Whether the business tracks stock (#800): off for every business until an owner or admin turns it on in Settings.
 * While it is off no screen shows stock, and the server writes none. Read from the business profile (the same query
 * the settings pages use); undefined while it loads, so a screen shows nothing about stock until it knows.
 */
export function useStockOn(businessId: string, enabled = true): boolean | undefined {
  const support = useSupportView();
  const profile = useQuery<Profile, ApiError>({
    queryKey: ["b", businessId, "profile"],
    enabled: enabled && Boolean(businessId) && !support,
    staleTime: 30_000,
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/profile", { params: { path: { business_id: businessId } } })),
  });
  // Support shared the products but not the settings can't read the profile (D-195). A stock figure is null while stock is off.
  const first = useQuery<StockPage, ApiError>({
    queryKey: [...stockKey(businessId), "on"],
    enabled: enabled && Boolean(businessId && support && canViewProducts(support)),
    staleTime: 30_000,
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/stock", { params: { path: { business_id: businessId }, query: { limit: 1 } } })),
  });
  if (support) return first.data?.items[0] && first.data.items[0].on_hand !== null;
  return profile.data?.stock_tracking;
}
type StockPage = components["schemas"]["StockPageOut"];
export type Only = "no_stock" | "price_needed";
export const stockKey = (businessId: string) => ["b", businessId, "stock"] as const;

/**
 * Which products have no stock, and which still need a selling price, for the invoice page's notes.
 * One look at the first page of each filter; a product beyond the first page just gets no note.
 */
function useFlag(businessId: string, only: Only, enabled: boolean) {
  return useQuery<StockPage, ApiError>({
    queryKey: [...stockKey(businessId), "flags", only],
    enabled: enabled && Boolean(businessId),
    staleTime: 30_000,
    retry: false,
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/stock", { params: { path: { business_id: businessId }, query: { only, limit: 100 } } })),
  });
}

export function useStockFlags(businessId: string, enabled: boolean) {
  const none = useFlag(businessId, "no_stock", enabled);
  const price = useFlag(businessId, "price_needed", enabled);
  return {
    noStock: new Set(none.data?.items.map((i) => i.product_id) ?? []),
    priceNeeded: new Set(price.data?.items.map((i) => i.product_id) ?? []),
  };
}

export type Movement = components["schemas"]["MovementOut"];
type MovementPage = components["schemas"]["MovementPageOut"];
const productStockKey = (businessId: string, productId: string) => [...stockKey(businessId), "product", productId] as const;

/** One product's stock line: on hand, its unit, and whether opening stock is entered yet (#797). */
export function useProductStock(businessId: string, productId: string) {
  return useQuery<StockItem, ApiError>({
    queryKey: productStockKey(businessId, productId),
    enabled: Boolean(businessId && productId),
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/products/{product_id}/stock", { params: { path: { business_id: businessId, product_id: productId } } })),
  });
}

/** The product's stock history, newest first (the server's order); the first 50 entries. */
export function useMovements(businessId: string, productId: string) {
  return useQuery<MovementPage, ApiError>({
    queryKey: [...productStockKey(businessId, productId), "movements"],
    enabled: Boolean(businessId && productId),
    queryFn: () =>
      call(() =>
        api.GET("/api/v1/b/{business_id}/products/{product_id}/stock-movements", {
          params: { path: { business_id: businessId, product_id: productId }, query: { limit: 50 } },
        }),
      ),
  });
}

export type StockEntry =
  | { kind: "opening"; quantity: string; occurred_on: string; unit_cost: string | null }
  | { kind: "adjustment"; quantity: string; occurred_on: string; reason: string };

/**
 * Opening stock or an adjustment. One Idempotency-Key per attempt: a retry after a dropped answer returns the first
 * entry instead of adding a second; a refusal from the server starts a fresh key for the corrected entry.
 */
export function useAddStock(businessId: string, productId: string) {
  const queryClient = useQueryClient();
  const key = useRef(crypto.randomUUID());
  return useMutation<Movement, ApiError, StockEntry>({
    mutationFn: (entry) => {
      const params = { path: { business_id: businessId, product_id: productId }, header: { "Idempotency-Key": key.current } };
      return entry.kind === "opening"
        ? call(() =>
            api.POST("/api/v1/b/{business_id}/products/{product_id}/opening-stock", {
              params,
              body: { quantity: entry.quantity, occurred_on: entry.occurred_on, unit_cost: entry.unit_cost },
            }),
          )
        : call(() =>
            api.POST("/api/v1/b/{business_id}/products/{product_id}/stock-adjustments", {
              params,
              body: { quantity: entry.quantity, occurred_on: entry.occurred_on, reason: entry.reason },
            }),
          );
    },
    onSuccess: () => {
      key.current = crypto.randomUUID();
      queryClient.invalidateQueries({ queryKey: stockKey(businessId) });
      queryClient.invalidateQueries({ queryKey: ["b", businessId, "products"] });
    },
    onError: (e) => {
      if (e.status !== 0) key.current = crypto.randomUUID();
    },
  });
}

/** Undo one entry: a reversal row of the opposite sign; the original stays in the history. */
export function useUndoMovement(businessId: string) {
  const queryClient = useQueryClient();
  return useMutation<Movement, ApiError, { movementId: string; reason: string }>({
    mutationFn: ({ movementId, reason }) =>
      call(() =>
        api.POST("/api/v1/b/{business_id}/stock-movements/{movement_id}/reversals", {
          params: { path: { business_id: businessId, movement_id: movementId }, header: { "Idempotency-Key": `undo-${movementId}` } },
          body: { reason },
        }),
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: stockKey(businessId) });
      queryClient.invalidateQueries({ queryKey: ["b", businessId, "products"] });
    },
  });
}
