import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { signOut } from "../../auth/session";
import { useFeatures } from "../../auth/useFeatures";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { formatDateTimeIst } from "../../format/dates";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { CheckboxGroup } from "../../kit/CheckboxGroup";
import { Field } from "../../kit/Field";
import { Loading } from "../../kit/Loading";
import { NotFound } from "../../kit/NotFound";
import { TopBar } from "../../kit/TopBar";
import { SettingsEyebrow } from "./SettingsEyebrow";

type Closure = components["schemas"]["ClosureOut"];

/** Only an owner may close the business (permission business.close, issue #699). */
export const CLOSERS = new Set(["owner"]);

/**
 * Settings › Your data › Close this business (issue #699 part 2). The owner needs a download from the last 7 days,
 * answers a short survey, may take the free-month offer and stay, may ask to be called, signs in again if their
 * sign-in is old, and types the business name. The business is then read only for the window (30 days) and erased
 * after it unless the owner presses Undo here. Shown only while the server's closure switch is on.
 */
export function ClosePage() {
  const { businessId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const features = useFeatures();
  const allowed = Boolean(business && CLOSERS.has(business.role) && features.account_closure);
  const client = useQueryClient();
  const navigate = useNavigate();
  const key = ["b", businessId, "closure"];
  const path = { path: { business_id: businessId } };

  const [reasons, setReasons] = useState<Record<string, boolean>>({});
  const [comment, setComment] = useState("");
  const [callMe, setCallMe] = useState(false);
  const [phone, setPhone] = useState("");
  const [name, setName] = useState("");
  const [stayed, setStayed] = useState<number | null>(null);

  const state = useQuery<Closure, ApiError>({
    queryKey: key,
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/closure", { params: path })),
    enabled: allowed,
  });
  const refresh = () =>
    Promise.all([client.invalidateQueries({ queryKey: key }), client.invalidateQueries({ queryKey: ["me"] })]);
  const offer = useMutation<{ months: number }, ApiError>({
    mutationFn: () =>
      call(() =>
        api.POST("/api/v1/b/{business_id}/closure/offer", {
          params: { ...path, header: { "idempotency-key": crypto.randomUUID() } },
        }),
      ),
    onSuccess: (r) => setStayed(r.months),
    onSettled: refresh,
  });
  const close = useMutation<{ erase_after: string }, ApiError>({
    mutationFn: () =>
      call(() =>
        api.POST("/api/v1/b/{business_id}/closure", {
          params: { ...path, header: { "idempotency-key": crypto.randomUUID() } },
          body: {
            reasons: Object.keys(reasons).filter((k) => reasons[k]),
            comment: comment.trim() || null,
            call_me: callMe,
            phone: callMe ? phone.trim() || null : null,
            confirm_name: name,
            offer_shown: Boolean(state.data?.offer_available),
          },
        }),
      ),
    onSettled: refresh,
  });
  const undo = useMutation<void, ApiError>({
    mutationFn: () => call(() => api.DELETE("/api/v1/b/{business_id}/closure", { params: path })),
    onSettled: refresh,
  });

  if (businesses.isPending || (allowed && state.isPending)) {
    return (
      <main className="page" aria-busy="true">
        <Loading />
      </main>
    );
  }
  if (!business || !allowed || state.error?.status === 404) return <NotFound />;
  const s = state.data;
  const here = `/b/${businessId}/settings/close`;
  const signInAgain = async () => {
    await signOut();
    navigate(`/signin?next=${encodeURIComponent(here)}`, { replace: true });
  };
  const error = [close.error, offer.error, undo.error, state.error].find((e) => e && e.code !== "reauth_required");

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page">
        <SettingsEyebrow businessId={businessId} />
        <h1>Close this business</h1>
        {error && <Banner tone="error">{errorText(error)}</Banner>}

        {s?.closing ? (
          <section className="panel pad" aria-labelledby="closing-now">
            <h2 id="closing-now">{business.display_name} is closing</h2>
            <p>
              It is read only. Your team and share links no longer work. On {formatDateTimeIst(s.erase_after ?? "")} its
              data is erased for good.
            </p>
            <p>
              Until then you can <Link to={`/b/${businessId}/settings/data`}>download all your data</Link> or undo the
              closing.
            </p>
            <Button type="button" busy={undo.isPending} onClick={() => undo.mutate()}>
              Undo closing
            </Button>
          </section>
        ) : stayed ? (
          <Banner>
            Thank you for staying. {stayed} month{stayed === 1 ? "" : "s"} of GST filing will be free once paid plans
            start. Nothing was closed.
          </Banner>
        ) : (
          s && (
            <form
              className="panel pad"
              onSubmit={(e) => {
                e.preventDefault();
                close.mutate();
              }}
            >
              <p className="lead">
                Closing makes the business read only at once. After {s.window_days} days all its data is erased and
                can't be brought back. Until then you can undo it.
              </p>

              <h2>1. Download your data</h2>
              {s.download_ready ? (
                <p>Done. You have a download from the last 7 days.</p>
              ) : (
                <Banner>
                  First <Link to={`/b/${businessId}/settings/data`}>download all your data</Link>. GST law asks you to keep
                  your records for 72 months.
                </Banner>
              )}

              <h2>2. Tell us why you are leaving</h2>
              <CheckboxGroup
                legend="Why are you closing? Choose all that apply."
                options={s.reasons.map((r) => ({ value: r.code, label: r.label }))}
                value={reasons}
                onChange={setReasons}
              />
              <label className="field">
                <span>Anything else we should know? (optional)</span>
                <textarea value={comment} maxLength={1000} rows={3} onChange={(e) => setComment(e.target.value)} />
              </label>

              {s.offer_available && (
                <section className="card" aria-labelledby="offer">
                  <h2 id="offer">Stay, and get {s.offer_months} month{s.offer_months === 1 ? "" : "s"} of GST filing free</h2>
                  <p>Keep your business on Kartaa and we will not charge you for GST filing for {s.offer_months} month{s.offer_months === 1 ? "" : "s"} once paid plans start.</p>
                  <Button type="button" variant="secondary" busy={offer.isPending} onClick={() => offer.mutate()}>
                    Stay and take the free month
                  </Button>
                </section>
              )}

              <h2>3. Can we call you first?</h2>
              <label className="check">
                <input type="checkbox" checked={callMe} onChange={(e) => setCallMe(e.target.checked)} /> Call me before my data
                is deleted
              </label>
              {callMe && (
                <Field label="Phone number" inputMode="tel" autoComplete="tel" value={phone} maxLength={20} onChange={(e) => setPhone(e.target.value)} />
              )}

              <h2>4. Confirm</h2>
              <Field
                label={`Type the business name: ${business.display_name}`}
                value={name}
                maxLength={300}
                autoComplete="off"
                onChange={(e) => setName(e.target.value)}
              />
              {close.error?.code === "reauth_required" && (
                <Banner>
                  To close the business, sign in again first. It's a check that it's really you.{" "}
                  <Button type="button" variant="link" onClick={signInAgain}>
                    Sign in again
                  </Button>
                </Banner>
              )}
              <div className="actions">
                <Button type="submit" variant="danger" busy={close.isPending} disabled={!s.download_ready}>
                  Close this business
                </Button>
              </div>
            </form>
          )
        )}
      </main>
    </>
  );
}
