import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { Banner } from "../../kit/Banner";
import { SelectField } from "../../kit/SelectField";

type SettingsOut = components["schemas"]["MarketplaceSettingsOut"];
type UnitOut = components["schemas"]["UnitOut"];
const MARKETPLACES = [
  { value: "amazon", label: "Amazon" },
  { value: "flipkart", label: "Flipkart" },
  { value: "meesho", label: "Meesho" },
] as const;

/**
 * The unit for each marketplace's sales (D-127, F2). The marketplaces' reports have no unit and the GST return needs
 * one from the portal's list, so check C-18 blocks until one is chosen. Nothing is preselected: pick the one that
 * matches how you sell (for most sellers, NOS or PCS). A product's own unit is used first where there is one.
 */
export function MarketplaceUnitsSection({ businessId, canEdit }: { businessId: string; canEdit: boolean }) {
  const queryClient = useQueryClient();
  const key = ["b", businessId, "marketplace-settings"];
  const saved = useQuery<SettingsOut, ApiError>({
    queryKey: key,
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/marketplace-settings", { params: { path: { business_id: businessId } } })),
  });
  const units = useQuery<UnitOut[], ApiError>({
    queryKey: ["b", businessId, "units"],
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/units", { params: { path: { business_id: businessId } } })),
  });
  const [savedFor, setSavedFor] = useState<string | null>(null);
  const save = useMutation<unknown, ApiError, { marketplace: "amazon" | "flipkart" | "meesho"; value: string }>({
    mutationFn: ({ marketplace, value }) =>
      call(() =>
        api.PUT("/api/v1/b/{business_id}/marketplace-settings/default-unit/{marketplace}", {
          params: { path: { business_id: businessId, marketplace } },
          body: { value },
        }),
      ),
    onSuccess: (_out, vars) => {
      setSavedFor(vars.marketplace);
      void queryClient.invalidateQueries({ queryKey: key });
      void queryClient.invalidateQueries({ queryKey: ["b", businessId, "returns"] });
    },
  });

  return (
    <section className="panel" aria-labelledby="marketplace-units">
      <div className="panel-h">
        <h2 id="marketplace-units">Unit for marketplace sales</h2>
      </div>
      <div className="pad">
        <p className="lead">
          The marketplaces' reports don't say the unit, and your GST return needs one from the GST portal's list. Until it is chosen, the
          return cannot be prepared. A product you have set up with the same SKU or name uses its own unit instead.
        </p>
        {(saved.isError || units.isError) && <Banner tone="error">We couldn't load this. {errorText((saved.error ?? units.error) as ApiError)}</Banner>}
        {saved.data &&
          MARKETPLACES.map((m) => (
            <SelectField
              key={m.value}
              label={`Unit for ${m.label} sales`}
              value={saved.data.default_units[m.value] ?? ""}
              placeholder={units.isPending ? "Loading units…" : "Choose a unit…"}
              options={(units.data ?? []).map((u) => ({ value: u.code, label: `${u.name} (${u.code})` }))}
              disabled={!canEdit || save.isPending}
              onChange={(e) => {
                setSavedFor(null);
                if (e.target.value) save.mutate({ marketplace: m.value, value: e.target.value });
              }}
            />
          ))}
        {save.isError && <Banner tone="error">{errorText(save.error)}</Banner>}
        {savedFor && <Banner>Saved.</Banner>}
      </div>
    </section>
  );
}
