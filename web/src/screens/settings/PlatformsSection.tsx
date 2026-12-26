import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { ConfirmChange } from "../../kit/ConfirmChange";
import { CheckboxGroup } from "../../kit/CheckboxGroup";
import { useInvoicingOff } from "../../kit/Invoicing";
import { PLATFORM_OPTIONS, type Channels } from "../onboarding/BusinessPage";
import { placesText } from "./changeTexts";

type ChannelsOut = components["schemas"]["ChannelsOut"];
const pick = (c: ChannelsOut): Channels => ({ amazon: c.amazon, flipkart: c.flipkart, meesho: c.meesho, own_invoices: c.own_invoices });
const same = (a: Channels, b: Channels) => PLATFORM_OPTIONS.every((o) => a[o.value] === b[o.value]);

/** Where the business sells (ON-2). Its own save, since the server keeps it apart from the profile. Anyone who can open Settings can see it; the server decides who can change it. */
export function PlatformsSection({ businessId, canEdit }: { businessId: string; canEdit: boolean }) {
  const queryClient = useQueryClient();
  const key = ["b", businessId, "channels"];
  const saved = useQuery<ChannelsOut, ApiError>({
    queryKey: key,
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/channels", { params: { path: { business_id: businessId } } })),
  });
  const [edited, setEdited] = useState<Channels | null>(null);
  const [asking, setAsking] = useState(false);
  const shown = edited ?? (saved.data ? pick(saved.data) : null);
  const save = useMutation<ChannelsOut, ApiError, Channels>({
    mutationFn: (body) => call(() => api.PUT("/api/v1/b/{business_id}/channels", { params: { path: { business_id: businessId } }, body })),
    onSuccess: (out) => {
      queryClient.setQueryData(key, out);
      void queryClient.invalidateQueries({ queryKey: ["b", businessId, "home"] }); // the checklist counts this answer
      setEdited(null);
    },
    onSettled: () => setAsking(false),
  });
  // Someone who only makes invoices in Kartaa has no other place (#816); with invoicing off, sales must come from somewhere.
  const invoicingOff = useInvoicingOff(businessId);
  const none = invoicingOff && shown ? !Object.values(shown).some(Boolean) : false;
  const dirty = Boolean(shown && saved.data && !same(shown, pick(saved.data)));
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (dirty && !none) setAsking(true);
  };

  return (
    <section className="panel" aria-labelledby="platforms">
      <div className="panel-h">
        <h2 id="platforms">Marketplaces you sell on</h2>
      </div>
      <div className="pad">
      {saved.isError && <Banner tone="error">We couldn't load this. {errorText(saved.error)}</Banner>}
      {shown && (
        <form onSubmit={submit} noValidate>
          <CheckboxGroup<keyof Channels>
            legend="Where do your sales come from, besides invoices made in Kartaa?"
            options={PLATFORM_OPTIONS}
            value={shown}
            onChange={(v) => {
              if (save.isSuccess || save.isError) save.reset();
              setEdited(v);
            }}
            hint={invoicingOff ? "Tick every one that applies. At least one is needed while invoicing is off." : "Tick every one that applies, or none if you only make invoices in Kartaa."}
            error={none ? "Pick at least one to continue." : undefined}
            disabled={!canEdit}
          />
          {save.isError && <Banner tone="error">{errorText(save.error)}</Banner>}
          {save.isSuccess && <Banner>Saved. Deadlines updated.</Banner>}
          {canEdit && (
            <div className="actions">
              <Button type="submit" disabled={!dirty || none}>
                Save where you sell
              </Button>
            </div>
          )}
        </form>
      )}
      {asking && shown && saved.data && (
        <ConfirmChange text={placesText(pick(saved.data), shown)} busy={save.isPending} onConfirm={() => save.mutate(shown)} onBack={() => setAsking(false)} />
      )}
      </div>
    </section>
  );
}
