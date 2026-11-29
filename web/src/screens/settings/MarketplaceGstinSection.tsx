import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { Field } from "../../kit/Field";

type SettingsOut = components["schemas"]["MarketplaceSettingsOut"];
type GstinOut = components["schemas"]["OperatorGstinOut"];

/**
 * Flipkart's GSTIN for the seller's state (D-127, F1). Flipkart's sales report does not carry it, and the GST return
 * needs it for sales through an e-commerce operator, so the check C-21 stays blocking until it is entered here.
 * The format, check character and state are checked by the server; a different state or a GSTIN that does not end
 * the way a TCS one does is only a warning.
 */
export function MarketplaceGstinSection({ businessId, canEdit }: { businessId: string; canEdit: boolean }) {
  const queryClient = useQueryClient();
  const key = ["b", businessId, "marketplace-settings"];
  const saved = useQuery<SettingsOut, ApiError>({
    queryKey: key,
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/marketplace-settings", { params: { path: { business_id: businessId } } })),
  });
  const [typed, setTyped] = useState<string | null>(null);
  const current = saved.data?.flipkart_gstin.value ?? "";
  const shown = typed ?? current;
  const save = useMutation<GstinOut, ApiError, string>({
    mutationFn: (value) =>
      call(() => api.PUT("/api/v1/b/{business_id}/marketplace-settings/flipkart-gstin", { params: { path: { business_id: businessId } }, body: { value } })),
    onSuccess: (out) => {
      queryClient.setQueryData<SettingsOut>(key, (old) => (old ? { ...old, flipkart_gstin: out } : old));
      void queryClient.invalidateQueries({ queryKey: ["b", businessId, "returns"] }); // a return's checks may now pass
      setTyped(null);
    },
  });
  const dirty = shown.trim() !== "" && shown.trim().toUpperCase() !== current;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (dirty) save.mutate(shown);
  };
  const warnings = save.data?.warnings ?? saved.data?.flipkart_gstin.warnings ?? [];

  return (
    <section className="panel" aria-labelledby="flipkart-gstin">
      <div className="panel-h">
        <h2 id="flipkart-gstin">Flipkart's GSTIN for your state</h2>
      </div>
      <div className="pad">
        {saved.isError && <Banner tone="error">We couldn't load this. {errorText(saved.error)}</Banner>}
        {saved.data && (
          <form onSubmit={submit} noValidate>
            <p className="lead">
              Flipkart's sales report does not include it, and your GST return needs it for sales made through Flipkart. Until it is
              entered, the return cannot be prepared.
            </p>
            <Field
              label="Flipkart's GSTIN for your state"
              value={shown}
              onChange={(e) => {
                if (save.isSuccess || save.isError) save.reset();
                setTyped(e.target.value);
              }}
              disabled={!canEdit}
              autoComplete="off"
              maxLength={15}
              hint="On the GST portal: Services, Returns, Returns Dashboard, pick the month, GSTR-2A, Part C, TCS Credits. It shows once Flipkart has filed its GSTR-8 for that month. Flipkart's own GSTR return report (sheet “Section 3 in GSTR-8”, column “GSTIN of Flipkart.Com”) also has it."
              error={save.isError ? errorText(save.error) : undefined}
            />
            {warnings.map((w) => (
              <Banner key={w}>{w}</Banner>
            ))}
            {save.isSuccess && <Banner>Saved.</Banner>}
            {canEdit && (
              <div className="actions">
                <Button type="submit" busy={save.isPending} disabled={!dirty}>
                  Save Flipkart's GSTIN
                </Button>
              </div>
            )}
          </form>
        )}
      </div>
    </section>
  );
}
