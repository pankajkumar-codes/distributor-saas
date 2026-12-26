import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { formatDateTimeIst } from "../../format/dates";
import { Banner } from "../../kit/Banner";
import { ErrorDetail } from "../../kit/ErrorDetail";
import { Button } from "../../kit/Button";
import { ConfirmChange } from "../../kit/ConfirmChange";
import { Field } from "../../kit/Field";
import { NotFound } from "../../kit/NotFound";
import { TopBar } from "../../kit/TopBar";
import { SettingsEyebrow } from "./SettingsEyebrow";
import { supportAccessText } from "./changeTexts";
import { NoAccess } from "../../kit/NoAccess";
import { Loading } from "../../kit/Loading";

type Grant = components["schemas"]["GrantOut"];
type Grants = components["schemas"]["GrantsOut"];

// The server answers anyone else 404 (support.grant and audit.view, docs/PERMISSIONS.md):
// owners give and end access, admins only see it, billing and CA never reach this screen.
export const SUPPORT_VIEWERS = new Set(["owner", "admin"]);
const REASON_MAX = 500; // GrantIn.reason

/**
 * Milliseconds until the first of `instants` still ahead (plus a second, so the server has
 * passed it too), for a refetch when a grant ends; false when none is ahead. Capped so a
 * timer never overflows.
 */
export function msUntilFirst(instants: string[], now: number = Date.now()): number | false {
  const ahead = instants.map((i) => Date.parse(i) - now).filter((ms) => ms > 0);
  return ahead.length ? Math.min(Math.min(...ahead) + 1000, 2 ** 31 - 1) : false;
}

const pages = (n: number) => `${n} page${n === 1 ? "" : "s"} viewed`;

/**
 * Settings › Support access (LLD-2 §6.1, §10; mocks v11 M14). The length of a grant is the
 * server's (refdata support.grant_hours), so the button names no hours and the card shows
 * the end time the server sent.
 */
export function SupportPage() {
  const { businessId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const canView = Boolean(business && SUPPORT_VIEWERS.has(business.role));
  const isOwner = business?.role === "owner";
  const queryClient = useQueryClient();
  const queryKey = ["b", businessId, "support-grants"];
  const grants = useQuery<Grants, ApiError>({
    queryKey,
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/support-grants", { params: { path: { business_id: businessId } } })),
    enabled: canView,
    // An active grant expires on its own: reload then, so the card doesn't stay "on".
    refetchInterval: (q) => msUntilFirst(q.state.data?.grants.filter((g) => g.status === "active").map((g) => g.expires_at) ?? []),
  });
  const [reason, setReason] = useState("");
  const [said, setSaid] = useState("");
  const [asking, setAsking] = useState<"give" | "end" | null>(null);
  const refresh = () => queryClient.invalidateQueries({ queryKey });

  const give = useMutation<Grant, ApiError, string>({
    mutationFn: (why) =>
      call(() =>
        api.POST("/api/v1/b/{business_id}/support-grants", {
          params: { path: { business_id: businessId } },
          body: why.trim() ? { reason: why.trim() } : {},
        }),
      ),
    onSuccess: (g) => {
      setReason("");
      setSaid(`Support can view your business until ${formatDateTimeIst(g.expires_at)}. This is in your audit log.`);
      refresh();
    },
    onSettled: () => setAsking(null),
  });
  const revoke = useMutation<Grant, ApiError, string>({
    mutationFn: (grantId) =>
      call(() =>
        api.POST("/api/v1/b/{business_id}/support-grants/{grant_id}/revoke", {
          params: { path: { business_id: businessId, grant_id: grantId } },
        }),
      ),
    onSuccess: () => {
      setSaid("Support access ended. It stops on their next request. This is in your audit log.");
      refresh();
    },
    // 409 grant_ended: it ended meanwhile (expired, or another owner ended it); show the list as it is now.
    onError: (e) => {
      if (e.status === 409) refresh();
    },
    onSettled: () => setAsking(null),
  });

  if (businesses.isPending) {
    return (
      <main className="page" aria-busy="true">
        <Loading />
      </main>
    );
  }
  if (businesses.error) {
    return (
      <main className="page">
        <Banner tone="error">{errorText(businesses.error)}<ErrorDetail error={businesses.error} /></Banner>
      </main>
    );
  }
  if (!business) return <NotFound />;
  if (!canView) return <NoAccess businessId={businessId} />;
  if (grants.error?.status === 404) return <NotFound />;

  const list = grants.data?.grants ?? [];
  const active = list.find((g) => g.status === "active");
  const past = list.filter((g) => g.status !== "active");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setAsking("give");
  };
  const giveNow = () => {
    setSaid("");
    revoke.reset();
    give.mutate(reason);
  };
  const endNow = (grantId: string) => {
    setSaid("");
    give.reset();
    revoke.mutate(grantId);
  };
  const failed = give.error ?? revoke.error;
  const auditLink = <Link to={`/b/${businessId}/settings/audit?kind=support`}>See it in the audit log</Link>;

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page">
        <SettingsEyebrow businessId={businessId} here="Support access" />
        <h1>Support access</h1>
        <p className="lead">
          Our support team can't see your business unless you let them. Access is read-only, ends on its own, and every page
          they open goes into your audit log.
        </p>
        {!isOwner && <p className="hint">Only an owner can give or end support access.</p>}
        {said && (
          <Banner>
            {said} {auditLink}
          </Banner>
        )}
        {failed && <Banner tone="error">{failed.message || errorText(failed)}</Banner>}
        {grants.error && (
          <Banner tone="error">
            {errorText(grants.error)}<ErrorDetail error={grants.error} />{" "}
            <Button type="button" variant="link" onClick={() => grants.refetch()}>
              Try again
            </Button>
          </Banner>
        )}
        {grants.isPending && <Loading query={grants} />}

        {grants.data && active && (
          <section className="card" aria-labelledby="support-on">
            <h2 id="support-on">Support can view your business</h2>
            <p>On until {formatDateTimeIst(active.expires_at)}.</p>
            <p className="hint">
              Given by {active.given_by.name} on {formatDateTimeIst(active.given_at)}
              {active.reason ? ` · “${active.reason}”` : ""} · {pages(active.pages_viewed)} so far
            </p>
            <p>{auditLink}</p>
            {isOwner && (
              <Button type="button" onClick={() => setAsking("end")}>
                End access now
              </Button>
            )}
          </section>
        )}

        {grants.data && !active && (
          <section className="card" aria-labelledby="support-off">
            <h2 id="support-off">No support access right now</h2>
            {isOwner && (
              <form onSubmit={submit} noValidate>
                <Field
                  label="What it's for (optional)"
                  hint="For example, a ticket number. It goes into your audit log."
                  value={reason}
                  maxLength={REASON_MAX}
                  onChange={(e) => setReason(e.target.value)}
                  error={give.error?.field === "reason" ? give.error.message : undefined}
                />
                <p className="hint">
                  Support can see your data but can't change anything or file returns, and they never see your password.
                  Access ends on its own; you can end it sooner.
                </p>
                <Button type="submit">
                  Give support read-only access
                </Button>
              </form>
            )}
          </section>
        )}

        {asking === "give" && !active && (
          <ConfirmChange text={supportAccessText(true)} busy={give.isPending} onConfirm={giveNow} onBack={() => setAsking(null)} />
        )}
        {asking === "end" && active && (
          <ConfirmChange text={supportAccessText(false)} busy={revoke.isPending} onConfirm={() => endNow(active.id)} onBack={() => setAsking(null)} />
        )}

        {grants.data && past.length > 0 && (
          <section aria-labelledby="support-past">
            <h2 id="support-past">Past access</h2>
            <p>{auditLink}</p>
            <table className="products">
              <thead>
                <tr>
                  <th scope="col">Given</th>
                  <th scope="col">Ended</th>
                  <th scope="col">By</th>
                  <th scope="col">For</th>
                  <th scope="col">Pages viewed</th>
                </tr>
              </thead>
              <tbody>
                {past.map((g) => (
                  <tr key={g.id}>
                    <td data-label="Given">{formatDateTimeIst(g.given_at)}</td>
                    <td data-label="Ended">
                      {g.ended_at ? formatDateTimeIst(g.ended_at) : "—"} ·{" "}
                      {g.status === "revoked" ? `ended early by ${g.ended_by?.name ?? "an owner"}` : "expired"}
                    </td>
                    <td data-label="By">{g.given_by.name}</td>
                    <td data-label="For">{g.reason ?? "—"}</td>
                    <td data-label="Pages viewed">{g.pages_viewed}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        )}
      </main>
    </>
  );
}
