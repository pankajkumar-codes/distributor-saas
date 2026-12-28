import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { api, call } from "../api/client";
import type { ApiError } from "../api/errors";
import type { components } from "../api/schema";
import { Banner } from "./Banner";
import { useSupportView } from "./SupportView";
import { NOT_SUPPORTED } from "./TaxpayerTypeField";

type Profile = components["schemas"]["ProfileOut"];

/**
 * #869 on Home and Your GST filing: a business that hasn't said its GST registration type yet (it signed up before the
 * question) is asked, and nothing else changes for it; one that isn't a regular taxpayer is told invoices and returns
 * are off. Shares the profile query with the settings pages, so a change there shows here at once.
 */
export function TaxpayerNotice({ businessId }: { businessId: string }) {
  const support = useSupportView();
  const profile = useQuery<Profile, ApiError>({
    queryKey: ["b", businessId, "profile"],
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/profile", { params: { path: { business_id: businessId } } })),
    enabled: Boolean(businessId) && !support,
  });
  if (support || !profile.data) return null;
  const kind = profile.data.taxpayer_type;
  const setup = <Link to={`/b/${businessId}/settings#company`}>Business setup</Link>;
  if (kind == null) {
    return (
      <Banner>
        Tell us your GST registration type in {setup}. Kartaa prepares invoices and returns for regular taxpayers.
      </Banner>
    );
  }
  if (kind !== "regular") {
    return (
      <Banner tone="warn">
        {NOT_SUPPORTED} If your registration is regular, change it in {setup}.
      </Banner>
    );
  }
  return null;
}
