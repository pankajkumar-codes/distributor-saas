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
type Market = "flipkart" | "amazon";

const TEXT: Record<Market, { name: string; report: string; summary: string; hint: string }> = {
  flipkart: {
    name: "Flipkart",
    report: "Flipkart's sales report does not include it",
    summary: "Flipkart's GSTR Return Report",
    hint: "On the GST portal: Services, Returns, Returns Dashboard, pick the month, GSTR-2A, Part C, TCS Credits. It shows once Flipkart has filed its GSTR-8 for that month. Flipkart's own GSTR return report (sheet “Section 3 in GSTR-8”, column “GSTIN of Flipkart.Com”) also has it.",
  },
  amazon: {
    name: "Amazon",
    report: "Amazon's tax reports do not include it",
    summary: "Amazon's Ready-to-File GSTR-1 workbook",
    hint: "On the GST portal: Services, Returns, Returns Dashboard, pick the month, GSTR-2A, Part C, TCS Credits. Or in Amazon's GSTR-1 report from Seller Central, column “E-Commerce GSTIN”. It starts with your state code. If you have more than one GST registration, enter it for each one.",
  },
};

/**
 * A marketplace's GSTIN for the seller's state (D-127 for Flipkart, #626 for Amazon). Neither marketplace's report carries
 * it, and the GST return needs it for sales made through an e-commerce operator, so the check C-21 stays blocking until it
 * is entered here. The format, check character and state are checked by the server; a different state, a GSTIN that does
 * not end the way a TCS one does, the seller's own GSTIN or the other marketplace's are only warnings.
 */
export function MarketplaceGstinSection({ businessId, canEdit, market = "flipkart" }: { businessId: string; canEdit: boolean; market?: Market }) {
  const queryClient = useQueryClient();
  const key = ["b", businessId, "marketplace-settings"];
  const field = market === "amazon" ? "amazon_gstin" : "flipkart_gstin";
  const text = TEXT[market];
  const saved = useQuery<SettingsOut, ApiError>({
    queryKey: key,
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/marketplace-settings", { params: { path: { business_id: businessId } } })),
  });
  const [typed, setTyped] = useState<string | null>(null);
  const current = saved.data?.[field].value ?? "";
  const shown = typed ?? current;
  const save = useMutation<GstinOut, ApiError, string>({
    mutationFn: (value) =>
      market === "amazon"
        ? call(() => api.PUT("/api/v1/b/{business_id}/marketplace-settings/amazon-gstin", { params: { path: { business_id: businessId } }, body: { value } }))
        : call(() => api.PUT("/api/v1/b/{business_id}/marketplace-settings/flipkart-gstin", { params: { path: { business_id: businessId } }, body: { value } })),
    onSuccess: (out) => {
      queryClient.setQueryData<SettingsOut>(key, (old) => (old ? { ...old, [field]: out } : old));
      void queryClient.invalidateQueries({ queryKey: ["b", businessId, "returns"] });
      void queryClient.invalidateQueries({ queryKey: ["b", businessId, "return"] }); // the open return: its checks may now pass
      setTyped(null);
    },
  });
  const dirty = shown.trim() !== "" && shown.trim().toUpperCase() !== current;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (dirty) save.mutate(shown);
  };
  const warnings = save.data?.warnings ?? saved.data?.[field].warnings ?? [];
  const heading = `${text.name}'s GSTIN for your state`;

  return (
    <section className="panel" aria-labelledby={`${market}-gstin`}>
      <div className="panel-h">
        <h2 id={`${market}-gstin`}>{heading}</h2>
      </div>
      <div className="pad">
        {saved.isError && <Banner tone="error">We couldn't load this. {errorText(saved.error)}</Banner>}
        {saved.data && (
          <form onSubmit={submit} noValidate>
            <p className="lead">
              {text.report}, and your GST return needs it for sales made through {text.name}. If you upload{" "}
              {text.summary}, Kartaa reads it from there. Otherwise enter it here, or the return cannot be prepared.
            </p>
            <Field
              label={heading}
              value={shown}
              onChange={(e) => {
                if (save.isSuccess || save.isError) save.reset();
                setTyped(e.target.value);
              }}
              disabled={!canEdit}
              autoComplete="off"
              maxLength={15}
              hint={text.hint}
              error={save.isError ? errorText(save.error) : undefined}
            />
            {warnings.map((w) => (
              <Banner key={w}>{w}</Banner>
            ))}
            {save.isSuccess && <Banner>Saved.</Banner>}
            {canEdit && (
              <div className="actions">
                <Button type="submit" busy={save.isPending} disabled={!dirty}>
                  Save {text.name}'s GSTIN
                </Button>
              </div>
            )}
          </form>
        )}
      </div>
    </section>
  );
}
