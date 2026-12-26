import { useQuery, useQueryClient } from "@tanstack/react-query";

import { api, call } from "../api/client";
import type { ApiError } from "../api/errors";
import type { Membership } from "./landing";
import { FEATURES_KEY, FEATURES_OFF } from "./useFeatures";

export const SUPPORT_ROLE = "support";

/**
 * The businesses this user can open. A member gets their memberships. Support staff have
 * none (AC2-14), so for them the businesses with a live grant are asked for: each comes back
 * with role "support" and the grant's end. The server checks the grant on every request.
 */
export function useMyBusinesses() {
  const client = useQueryClient();
  return useQuery<Membership[], ApiError>({
    queryKey: ["me", "businesses"],
    queryFn: async () => {
      const mine = await call(() => api.GET("/api/v1/me/businesses"));
      client.setQueryData(FEATURES_KEY, mine.features ?? FEATURES_OFF); // read by useFeatures (D-135)
      if (!mine.is_support) return mine.businesses;
      const { grants } = await call(() => api.GET("/api/v1/support/grants"));
      return grants.map((g) => ({
        business_id: g.business_id,
        display_name: g.business_name,
        gstin: null,
        role: SUPPORT_ROLE,
        support_ends_at: g.expires_at,
        support_sections: g.sections,
        support_reason: g.reason,
        support_given_by: g.given_by,
      }));
    },
  });
}
