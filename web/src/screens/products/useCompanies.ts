import { useQuery } from "@tanstack/react-query";

import { api, call } from "../../api/client";
import type { ApiError } from "../../api/errors";
import type { components } from "../../api/schema";

export type Company = components["schemas"]["CompanyOut"];

/** Every company the business's products name (#989), for the Products filter and the company box's suggestions. */
export function useCompanies(businessId: string, enabled: boolean) {
  return useQuery<Company[], ApiError>({
    queryKey: ["b", businessId, "product-companies"],
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/product-companies", { params: { path: { business_id: businessId } } })),
    enabled,
  });
}
