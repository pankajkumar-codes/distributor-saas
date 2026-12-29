import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { Field } from "../../kit/Field";
import { SelectField } from "../../kit/SelectField";
import type { ReturnDetail } from "./returns";

type UnitOut = components["schemas"]["UnitOut"];
type Source = ReturnDetail["to_fill"]["units"][number];
type Operator = ReturnDetail["to_fill"]["operator_gstins"][number];

const NAMES: Record<Source, string> = { amazon: "Amazon", flipkart: "Flipkart", meesho: "Meesho", own_invoices: "your own invoices" };
const list = (names: string[]) => (names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`);

/** A saved setting changes every return, the open one too, and the settings page. */
export function useSettingsChanged(businessId: string) {
  const queryClient = useQueryClient();
  return () => Promise.all(["marketplace-settings", "returns", "return"].map((k) => queryClient.invalidateQueries({ queryKey: ["b", businessId, k] })));
}

/**
 * Check C-18 on the check itself (#934): one unit for every sale that has none, whichever marketplace it came from. The
 * unit used for the seller's other sales is offered; nothing is saved until they press the button.
 */
export function UnitFix({ businessId, sources, hint }: { businessId: string; sources: Source[]; hint: string | null }) {
  const [picked, setPicked] = useState<string | null>(null);
  const changed = useSettingsChanged(businessId);
  const units = useQuery<UnitOut[], ApiError>({
    queryKey: ["b", businessId, "units"],
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/units", { params: { path: { business_id: businessId } } })),
  });
  const save = useMutation<void, ApiError, string>({
    mutationFn: async (value) => {
      for (const marketplace of sources)
        await call(() => api.PUT("/api/v1/b/{business_id}/marketplace-settings/default-unit/{marketplace}", { params: { path: { business_id: businessId, marketplace } }, body: { value } }));
    },
    onSettled: changed, // the ones saved before a failure count too
  });
  const value = picked ?? hint ?? "";
  return (
    <form
      className="fix"
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate(value);
      }}
    >
      <p>
        The sales files from {list(sources.map((s) => NAMES[s]))} don't say how the goods are counted, and the GST portal asks for it. Choose it once for all of these sales. If you sell single items, that is usually pieces or numbers.
      </p>
      <div className="fix-row">
        <SelectField
          label="How are these goods counted?"
          value={value}
          placeholder={units.isPending ? "Loading units…" : "Choose a unit…"}
          options={(units.data ?? []).map((u) => ({ value: u.code, label: `${u.name} (${u.code})` }))}
          disabled={save.isPending}
          onChange={(e) => setPicked(e.target.value)}
        />
        <Button type="submit" busy={save.isPending} disabled={!value || !units.data}>
          Use for all these sales
        </Button>
      </div>
      {hint && picked === null && <p className="hint">Your other sales use {hint}, so it is filled in for you. Change it if these goods are counted differently.</p>}
      {(units.isError || save.isError) && <Banner tone="error">{errorText((save.error ?? units.error) as ApiError)}</Banner>}
    </form>
  );
}

const WHERE: Record<Operator, { file: string; more: string }> = {
  amazon: { file: "Amazon's Ready-to-File GSTR-1 workbook", more: "column “E-Commerce GSTIN” of that workbook" },
  flipkart: { file: "Flipkart's GSTR Return Report", more: "column “GSTIN of Flipkart.Com” of that report" },
};

/** Check C-21 on the check itself (#934): the marketplace's own GSTIN, read from its GST report, or typed once. */
export function OperatorFix({ businessId, market }: { businessId: string; market: Operator }) {
  const [typed, setTyped] = useState("");
  const changed = useSettingsChanged(businessId);
  const name = NAMES[market];
  const save = useMutation<components["schemas"]["OperatorGstinOut"], ApiError, string>({
    mutationFn: (value) =>
      market === "amazon"
        ? call(() => api.PUT("/api/v1/b/{business_id}/marketplace-settings/amazon-gstin", { params: { path: { business_id: businessId } }, body: { value } }))
        : call(() => api.PUT("/api/v1/b/{business_id}/marketplace-settings/flipkart-gstin", { params: { path: { business_id: businessId } }, body: { value } })),
    onSuccess: (out) => (out.warnings.length === 0 ? changed() : undefined), // a warning stays on screen until they decide
  });
  return (
    <form
      className="fix"
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate(typed.trim());
      }}
    >
      <p>
        The GST portal asks for {name}'s GSTIN beside your {name} sales. Upload {WHERE[market].file} and Kartaa reads it from there, or enter it once here.
      </p>
      <div className="fix-row">
        <Field
          label={`${name}'s GSTIN for your state`}
          value={typed}
          maxLength={15}
          autoComplete="off"
          onChange={(e) => {
            if (save.isError || save.isSuccess) save.reset();
            setTyped(e.target.value.toUpperCase());
          }}
          error={save.isError ? errorText(save.error) : undefined}
        />
        <Button type="submit" busy={save.isPending} disabled={!typed.trim()}>
          Save {name}'s GSTIN
        </Button>
      </div>
      {save.data?.warnings.map((w) => (
        <Banner key={w} tone="warn">
          {w}
        </Banner>
      ))}
      {save.data && save.data.warnings.length > 0 && (
        <Button variant="secondary" onClick={() => void changed()}>
          It is right, keep it
        </Button>
      )}
      <p className="hint">Where to find it: {WHERE[market].more}, or on the GST portal under Returns Dashboard, GSTR-2A, Part C, TCS Credits. It is not your own GSTIN.</p>
    </form>
  );
}
