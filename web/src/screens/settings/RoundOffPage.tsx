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
import { roundOffText } from "./changeTexts";

type Profile = components["schemas"]["ProfileOut"];
type Choice = "exact" | "rupee";
const OPTIONS: { value: Choice; label: string }[] = [
  { value: "exact", label: "Keep exact paise" },
  { value: "rupee", label: "Round to the nearest rupee" },
];
const choiceOf = (p: Profile): Choice => (p.round_off_total ? "rupee" : "exact");

/**
 * Settings › Round off (#780, D-174): whether invoice totals are rounded to the nearest rupee. Off until an owner or
 * admin turns it on; the other members see the choice. The server keeps it on the business profile and does the rounding.
 */
export function RoundOffPage() {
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

  const save = useMutation<{ profile: Profile }, ApiError, { choice: Choice; version: number }>({
    mutationFn: ({ choice, version }) =>
      call(() =>
        api.PATCH("/api/v1/b/{business_id}/profile", {
          params: { path, header: { "If-Match": String(version) } },
          body: { round_off_total: choice === "rupee" },
        }),
      ),
    onSuccess: (out) => {
      client.setQueryData(key, out.profile);
      client.invalidateQueries({ queryKey: ["b", businessId, "draft"] }); // an open draft's total depends on it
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
        <SettingsEyebrow businessId={businessId} here="Round off" />
        <h1>Round off</h1>
        <p className="lead">
          Choose how the total of an invoice is shown. When it is rounded, the difference prints on its own Round off
          line. The taxable value and GST always stay exact.
        </p>
        {save.error && (
          <Banner tone="error">
            {save.error.code === "stale_record" ? "Someone else changed the business details at the same time. Press Save again." : errorText(save.error)}
          </Banner>
        )}
        {save.isSuccess && picked === null && (
          <Banner>{saved === "rupee" ? "Saved. New invoices round to the nearest rupee." : "Saved. New invoices show exact paise."}</Banner>
        )}
        <section className="panel pad" aria-label="Round off">
          {canEditSettings(business.role) ? (
            <>
              <RadioGroup
                legend="Invoice total"
                name="round-off"
                options={OPTIONS}
                value={choice}
                onChange={setPicked}
                hint="Rounded, ₹100.49 becomes ₹100 and ₹100.50 becomes ₹101. This applies to invoices you issue from now on. Invoices already issued don't change, and a credit or debit note follows its invoice."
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
            text={roundOffText(choice === "rupee")}
            busy={save.isPending}
            onConfirm={() => save.mutate({ choice, version: p.version })}
            onBack={() => setAsking(false)}
          />
        )}
      </main>
    </>
  );
}
