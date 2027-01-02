import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";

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
import { stockText } from "./changeTexts";

type Profile = components["schemas"]["ProfileOut"];
type Choice = "off" | "on";
const OPTIONS: { value: Choice; label: string }[] = [
  { value: "off", label: "Don't track stock" },
  { value: "on", label: "Track stock" },
];

/**
 * Settings › Stock (#800): whether the business tracks stock. Off for every business until an owner or admin turns it
 * on; the other members see the choice. While it is off, no screen shows stock and invoices, notes and purchase bills
 * move none. Turning it on starts afresh from opening stock; the server keeps earlier entries but no longer counts them.
 */
export function StockSettingPage() {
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
          body: { stock_tracking: choice === "on" },
        }),
      ),
    onSuccess: (out) => {
      client.setQueryData(key, out.profile);
      // Products, stock figures and an open draft's stock notes all depend on it.
      for (const k of ["products", "product", "stock", "draft"]) client.invalidateQueries({ queryKey: ["b", businessId, k] });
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
  const saved: Choice = p.stock_tracking ? "on" : "off";
  const choice = picked ?? saved;
  const since = p.stock_since ? new Date(p.stock_since).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : null;

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page">
        <SettingsEyebrow businessId={businessId} here="Stock" />
        <h1>Stock</h1>
        <p className="lead">
          Choose whether Kartaa keeps count of the goods you hold. When it does, each product shows how many are in stock,
          and invoices, credit and debit notes and purchase bills for goods you sell change that count.
        </p>
        {save.error && (
          <Banner tone="error">
            {save.error.code === "stale_record" ? "Someone else changed the business details at the same time. Press Save again." : errorText(save.error)}
          </Banner>
        )}
        {save.isSuccess && picked === null && (
          <Banner>
            {saved === "on"
              ? (
                <>
                  Saved. Stock is on. Open each product and enter its opening stock.{" "}
                  <Link to={`/b/${businessId}/products`}>Update the quantities of your current products</Link>
                </>
              )
              : "Saved. Stock is off. Nothing you sell or buy changes stock now."}
          </Banner>
        )}
        <section className="panel pad" aria-label="Stock">
          {canEditSettings(business.role) ? (
            <>
              <RadioGroup
                legend="Stock"
                name="stock-tracking"
                options={OPTIONS}
                value={choice}
                onChange={setPicked}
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
          {saved === "on" && since && <p className="mute">Stock has been on since {since}.</p>}
        </section>
        <section className="panel pad" aria-labelledby="stock-how-h">
          <h2 id="stock-how-h">What turning it on or off does</h2>
          <ul>
            <li>
              <strong>Off</strong> (the starting choice): no stock column, Add stock or stock history anywhere, and no
              &ldquo;no stock&rdquo; notes on invoices. Invoices, notes and purchase bills don&apos;t change stock.
            </li>
            <li>
              <strong>On</strong>: counting starts from the moment you turn it on. Enter each product&apos;s opening stock,
              the quantity you hold that day, on the product&apos;s page. After that, sales take stock out and purchase bills
              for goods you sell add it.
            </li>
            <li>
              <strong>Off and then on again</strong>: counting starts afresh. Earlier stock entries, including the
              whole earlier period when stock was on, are kept but no longer count or show, and nothing you sold or bought
              while it was off is added. Enter opening stock again for each product.
            </li>
          </ul>
        </section>
        {asking && (
          <ConfirmChange
            text={stockText(choice === "on")}
            busy={save.isPending}
            onConfirm={() => save.mutate({ choice, version: p.version })}
            onBack={() => setAsking(false)}
          />
        )}
      </main>
    </>
  );
}
