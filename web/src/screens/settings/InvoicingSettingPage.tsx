import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useParams } from "react-router-dom";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { canEditSettings, canViewSettings } from "../../auth/roles";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { FEATURES } from "../../features";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { ConfirmChange } from "../../kit/ConfirmChange";
import { Loading } from "../../kit/Loading";
import { NoAccess } from "../../kit/NoAccess";
import { NotFound } from "../../kit/NotFound";
import { MembersOnly } from "../../kit/SupportView";
import { RadioGroup } from "../../kit/RadioGroup";
import { TopBar } from "../../kit/TopBar";
import { SettingsEyebrow } from "./SettingsEyebrow";
import { invoicingText } from "./changeTexts";

type Profile = components["schemas"]["ProfileOut"];
type Choice = "on" | "off";
const MOST_DRAFTS = 100; // enough to count for a warning; beyond it the pop-up says "more than 100"
const OPTIONS: { value: Choice; label: string }[] = [
  { value: "on", label: "Make invoices in Kartaa" },
  { value: "off", label: "Don't make invoices in Kartaa" },
];
const choiceOf = (p: Profile): Choice => (p.invoicing_enabled ? "on" : "off");

/**
 * Settings › Invoicing (#814, D-186): whether the business makes invoices here at all. On until an owner or admin turns it
 * off, for a business that only prepares GST returns. The server refuses new invoices, notes and cancellations while it is off.
 */
export function InvoicingSettingPage() {
  const { businessId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const allowed = Boolean(FEATURES.invoicing && business && canViewSettings(business));
  const client = useQueryClient();
  const path = { business_id: businessId };
  const key = ["b", businessId, "profile"];
  const profile = useQuery<Profile, ApiError>({
    queryKey: key,
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/profile", { params: { path } })),
    enabled: allowed,
  });
  const [picked, setPicked] = useState<Choice | null>(null); // null: nothing changed on this page yet
  const [asking, setAsking] = useState(false); // the pop-up that says what Save will change

  // The pop-up says how many drafts would be left unfinished. If that can't be read, it says only that they are kept.
  const drafts = useQuery<components["schemas"]["DraftPageOut"], ApiError>({
    queryKey: ["b", businessId, "drafts", "count"],
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/drafts", { params: { path, query: { kind: "invoice", limit: MOST_DRAFTS } } })),
    enabled: allowed && canEditSettings(business!.role) && profile.data?.invoicing_enabled === true,
    retry: false,
  });
  const n = drafts.data?.items.length ?? 0;
  const unfinished = drafts.data?.has_more ? `more than ${MOST_DRAFTS}` : n ? String(n) : "";

  const save = useMutation<{ profile: Profile }, ApiError, { choice: Choice; version: number }>({
    mutationFn: ({ choice, version }) =>
      call(() =>
        api.PATCH("/api/v1/b/{business_id}/profile", {
          params: { path, header: { "If-Match": String(version) } },
          body: { invoicing_enabled: choice === "on" },
        }),
      ),
    onSuccess: (out) => {
      client.setQueryData(key, out.profile);
      for (const k of ["numbering", "home"]) client.invalidateQueries({ queryKey: ["b", businessId, k] }); // the menu, every button and Home's steps follow it
      setPicked(null);
    },
    // Someone else saved the profile first, or the answer was lost: show what is true now and keep the choice.
    onError: () => client.invalidateQueries({ queryKey: key }),
    onSettled: () => setAsking(false),
  });

  if (businesses.isPending || (allowed && profile.isPending)) {
    return (
      <main className="page" aria-busy="true">
        <Loading />
      </main>
    );
  }
  if (business && !canViewSettings(business)) return <NoAccess businessId={businessId} />;
  if (!business || !allowed) return <NotFound />;
  if (!profile.data) {
    return (
      <main className="page">
        <Banner tone="error">{errorText(profile.error!)}</Banner>
      </main>
    );
  }
  const p = profile.data;
  const saved = choiceOf(p);
  const choice = picked ?? saved;

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page">
        <SettingsEyebrow businessId={businessId} here="Invoicing" />
        <h1>Invoicing</h1>
        <p className="lead">
          Turn invoicing off if you use Kartaa only for your GST returns. Invoices you have already issued stay, and you can turn it
          on again at any time.
        </p>
        {save.error && (
          <Banner tone="error">
            {save.error.code === "stale_record" ? "Someone else changed the business details at the same time. Press Save again." : errorText(save.error)}
          </Banner>
        )}
        {save.isSuccess && picked === null && (
          <Banner>{saved === "on" ? "Saved. Invoicing is on." : "Saved. Invoicing is off."}</Banner>
        )}
        <section className="panel pad" aria-label="Invoicing">
          {canEditSettings(business.role) ? (
            <>
              <RadioGroup
                legend="Invoicing"
                name="invoicing"
                options={OPTIONS}
                value={choice}
                onChange={setPicked}
                hint="If you make your invoices in other software, you can still add them to your returns under Upload your reports."
              />
              <Button
                type="button"
                disabled={choice === saved}
                onClick={() => setAsking(true)}
              >
                Save
              </Button>
            </>
          ) : (
            <>
              <h2>{OPTIONS.find((o) => o.value === saved)!.label}</h2>
              <MembersOnly>
                <p>An owner or admin can change this.</p>
              </MembersOnly>
            </>
          )}
        </section>
        {asking && (
          <ConfirmChange
            text={invoicingText(choice === "on", unfinished)}
            busy={save.isPending}
            onConfirm={() => save.mutate({ choice, version: p.version })}
            onBack={() => setAsking(false)}
          />
        )}
      </main>
    </>
  );
}
