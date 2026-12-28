import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useLocation, useParams } from "react-router-dom";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { canCreateDocuments, canLockReturns, canViewReturns, canViewUploads, isSupport } from "../../auth/roles";
import { TIPS_ASK, TIPS_ASK_NOTE } from "../../consent";
import { FEATURES } from "../../features";
import { TOTP_PROMPTED, useMe } from "../../auth/useMe";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { formatDate, todayIst } from "../../format/dates";
import { addAmounts, formatRupees } from "../../format/money";
import { Banner } from "../../kit/Banner";
import { TaxpayerNotice } from "../../kit/TaxpayerNotice";
import { Button } from "../../kit/Button";
import { noPlaces, useChannels } from "../uploads/useChannels";
import { useInvoicingOff } from "../../kit/Invoicing";
import { TEAM_SITE } from "../../site";
import { SupportHome } from "./SupportHome";
import { NotFound } from "../../kit/NotFound";
import { Tabs, type Tab } from "../../kit/Tabs";
import { TopBar } from "../../kit/TopBar";
import { returnKey, useReturns, type ReturnDetail } from "../filing/returns";
import { warningText } from "../onboarding/warnings";
import { buyerOf } from "../invoices/buyer";
import { screenPath } from "./links";
import { currentReturn, nextDueReturn, overdueReturn } from "../filing/pick";
import { daysUntil, dueWords, nextStep, timeline, type NextStep } from "./nextStep";
import { Loading } from "../../kit/Loading";

type Home = components["schemas"]["HomeOut"];
type Drafts = components["schemas"]["DraftPageOut"];
type Documents = components["schemas"]["DocumentsOut"];
// LLD-6 §3. The API types it as a plain object until insights (S6) gives it a model.
// "Not now" on the two-step sign-in prompt keeps it away this long; the server remembers when, on every device.
export const TOTP_SNOOZE_DAYS = 30;

/** True while the person's last "Not now" (an ISO time from GET /me, or null) is under TOTP_SNOOZE_DAYS old. */
export function totpSnoozed(dismissedAt: string | null | undefined, now = Date.now()): boolean {
  if (!dismissedAt) return false;
  const at = Date.parse(dismissedAt);
  return Number.isFinite(at) && now - at < TOTP_SNOOZE_DAYS * 24 * 60 * 60 * 1000;
}

type Nudge = { key: string; severity: "block" | "warn" | "info"; title: string; detail?: string; due?: string; href?: string };

const SEVERITY = { block: "Needs action", warn: "Check", info: "For your information" } as const;
const RECENT = 3; // rows in the Recent invoices and Drafts tabs: the whole card stays on one screen

export function greeting(name: string | null | undefined): string {
  return name ? `Welcome, ${name}` : "Welcome";
}

function asNudge(row: Record<string, unknown>): Nudge | null {
  const { key, severity, title } = row;
  if (typeof key !== "string" || typeof title !== "string") return null;
  if (severity !== "block" && severity !== "warn" && severity !== "info") return null;
  const text = (v: unknown) => (typeof v === "string" ? v : undefined);
  return { key, severity, title, detail: text(row.detail), due: text(row.due), href: text(row.href) };
}

const Arrow = () => (
  <svg className="arr" viewBox="0 0 24 24" aria-hidden="true">
    <path d="M5 12h14M13 6l6 6-6 6" />
  </svg>
);

/** "Your next step": where the business is on its path, and one blue button for the current step. */
function NextStepCard({ step, overdue = false }: { step: NextStep; overdue?: boolean }) {
  return (
    <section className="guide" aria-labelledby="next-step">
      <div className="gk">
        <span className="chip chip-blue">Your next step</span>
        {overdue && <span className="chip chip-bad">Overdue</span>}
        {step.current >= 0 && (
          <span>
            Step {step.current + 1} of {step.steps.length}
          </span>
        )}
      </div>
      <h2 id="next-step">{step.title}</h2>
      <p className="hint">{step.hint}</p>
      {step.steps.length > 0 && (
        <ol className="path">
          {step.steps.map((s) => (
            <li key={s.label} className={s.state}>
              <span className="d" aria-hidden="true">
                {s.state === "done" ? "✓" : ""}
              </span>
              <span className="t">
                {s.label}
                <span className="visually-hidden">{s.state === "done" ? " (done)" : s.state === "cur" ? " (current step)" : " (not done)"}</span>
              </span>
              <span className="sub2">{s.sub}</span>
            </li>
          ))}
        </ol>
      )}
      {step.action && (
        <Link className="btn btn-primary" to={step.action.to}>
          {step.action.label} <Arrow />
        </Link>
      )}
      {step.alt && (
        <Link className="alt" to={step.alt.to}>
          {step.alt.label}
        </Link>
      )}
    </section>
  );
}

export { currentReturn, nextDueReturn, overdueReturn };

/** Today and the due dates of this month, as a track; on a phone, as a list. */
/** The month's sales and the tax on them (mocks R.home, #737), from the return's own totals; only once the return has sales. */
export function salesFigures(build: Pick<ReturnDetail, "members_count" | "totals"> | undefined) {
  if (!build || build.members_count === 0) return null;
  const t = build.totals?.liability;
  if (!t) return null;
  try {
    return { taxable: t.taxable_value, tax: addAmounts([t.igst, t.cgst, t.sgst, t.cess]) };
  } catch {
    return null; // an amount we can't read is not shown rather than guessed
  }
}

function Timeline({ today, rows, period, frequency, figures, figuresPeriod }: { today: string; rows: { form: string; due_date?: string | null; due_date_confirmed: boolean; period_label?: string }[]; period?: string; frequency?: string | null; figures?: { taxable: string; tax: string } | null; figuresPeriod?: string }) {
  const t = timeline(today, rows, period);
  const pct = (x: number) => `${(x * 100).toFixed(2)}%`;
  return (
    <section className="panel tl" aria-labelledby="timeline">
      <div className="between">
        <h2 id="timeline">{t.month}</h2>
        {period && (
          <span className="hint">
            Filing for {period}
            {frequency ? ` · ${frequency}` : ""}
          </span>
        )}
      </div>
      <div className={`tl-track${t.onTrack.some((k) => k.lifted) ? " lifted" : ""}`} aria-hidden="true">
        <div className="tl-line" />
        <div className="tl-fill" style={{ width: pct(t.todayAt) }} />
        {t.onTrack.map((k) => (
          <div key={k.key} className={`tl-m ${k.due ? "due" : "today"}${k.lifted ? " up" : ""}`} style={{ left: pct(k.at) }}>
            {/* The track shows the form only; the list under it (phone) keeps the period of an older return (#530, #737). */}
            <span className="lab">{k.label.replace(/ \(.*\)$/, "")}</span>
            <span className="d" />
            <span className="sub num">{formatDate(k.day).slice(0, 6)}</span>
          </div>
        ))}
      </div>
      <dl className="tl-list">
        {t.markers.map((k) => (
          <div key={k.key}>
            <dt>{k.due ? `${k.label} due` : k.label}</dt>
            <dd className="num">
              {formatDate(k.day)}
              {k.due ? ` · ${dueWords(daysUntil(k.day, today))}` : ""}
            </dd>
          </div>
        ))}
      </dl>
      {t.markers.length === 1 && <p className="hint">No due dates to show for this period yet. See Your GST filing.</p>}
      {figures && figuresPeriod && (
        <dl className="tl-figs">
          <div>
            <dt>{figuresPeriod} sales, taxable value</dt>
            <dd className="num">{formatRupees(figures.taxable)}</dd>
          </div>
          <div>
            <dt>Tax on {figuresPeriod} sales</dt>
            <dd className="num">{formatRupees(figures.tax)}</dd>
          </div>
        </dl>
      )}
    </section>
  );
}

/**
 * Home (mocks v16): the guided "Your next step" card on the left; the month timeline and a tabbed
 * panel (what needs attention, recent invoices, drafts) on the right. The business ID in the URL is
 * only a hint: the server decides access on every call, and a business not in /me/businesses is the
 * same NotFound as one that doesn't exist (LLD-1 §11.2).
 */
export function HomePage() {
  const { businessId = "" } = useParams();
  const business = useMyBusinesses().data?.find((b) => b.business_id === businessId);
  return TEAM_SITE && business && isSupport(business) ? <SupportHome business={business} /> : <BusinessHome />;
}

function BusinessHome() {
  const { businessId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const role = business?.role ?? "";
  const [tab, setTab] = useState(0);
  const today = todayIst();
  const home = useQuery<Home, ApiError>({
    queryKey: ["b", businessId, "home"],
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/home", { params: { path: { business_id: businessId } } })),
    enabled: Boolean(business),
  });
  // Only roles that may see returns ask for them; the others would get a 404.
  const filing = Boolean(business && canViewReturns(business));
  const returns = useReturns(businessId, undefined, filing);
  const open = (form: string) => currentReturn(returns.data?.returns ?? [], form, today);
  const gstr1 = open("GSTR1");
  const gstr1Overdue = !!gstr1 && gstr1 === overdueReturn(returns.data?.returns ?? [], "GSTR1", today);
  // The timeline is about this month's deadlines: the return due next, even while an overdue one leads the card.
  const gstr1Next = nextDueReturn(returns.data?.returns ?? [], "GSTR1", today) ?? gstr1;
  // The read-only build of that return says how far along the path it is (the same read as the return page).
  const build = useQuery<ReturnDetail, ApiError>({
    queryKey: [...returnKey(businessId, gstr1?.instance_id ?? ""), "detail"],
    queryFn: () =>
      call(() =>
        api.GET("/api/v1/b/{business_id}/returns/{instance_id}", { params: { path: { business_id: businessId, instance_id: gstr1?.instance_id ?? "" } } }),
      ),
    enabled: filing && !!gstr1,
    retry: false,
  });
  const before = build.data && build.data.members_count > 0 && !build.data.findings.some((f) => f.level === "block") && build.data.export.to_accept === 0;
  // Whether a file was made, and still matches the return; asked only once the steps before it are done.
  const changes = useQuery({
    queryKey: [...returnKey(businessId, gstr1?.instance_id ?? ""), "changes"],
    queryFn: () =>
      call(() =>
        api.GET("/api/v1/b/{business_id}/returns/{instance_id}/changes", { params: { path: { business_id: businessId, instance_id: gstr1?.instance_id ?? "" } } }),
      ),
    enabled: !!before && canLockReturns(role),
    retry: false,
  });
  const invoicing = FEATURES.invoicing && Boolean(business) && canCreateDocuments(role);
  const invoicingOff = useInvoicingOff(invoicing ? businessId : undefined); // #814
  const places = useChannels(businessId, Boolean(business && canViewUploads(business)), 5 * 60_000); // the menu reads it too (#816)
  const drafts = useQuery<Drafts, ApiError>({
    queryKey: ["b", businessId, "drafts", "list", "home"],
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/drafts", { params: { path: { business_id: businessId }, query: { kind: "invoice", limit: RECENT } } })),
    enabled: invoicing,
    retry: false,
  });
  const docs = useQuery<Documents, ApiError>({
    queryKey: ["b", businessId, "drafts", "documents", "home"],
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/documents", { params: { path: { business_id: businessId }, query: { limit: RECENT, offset: 0 } } })),
    enabled: invoicing,
    retry: false,
  });
  // Owners and CAs are asked to turn on two-step sign-in (H-1 item 3); nobody else is asked.
  const me = useMe({ enabled: Boolean(business && TOTP_PROMPTED.has(role)) });
  // Two-step sign-in stays optional (TD-4a): "Not now" hides the prompt at once and tells the server, which keeps it away
  // for TOTP_SNOOZE_DAYS. If that call fails, the prompt simply comes back on the next visit.
  const queryClient = useQueryClient();
  const [notNowClicked, setNotNowClicked] = useState(false);
  const notNow = useMutation<unknown, ApiError>({
    mutationFn: () => call(() => api.POST("/api/v1/me/totp-nudge/dismiss")),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["me"] }),
  });
  // Asked once about tips and offers (#839). It goes away at once; the server's record keeps it away for good. If the
  // answer didn't get through, the question comes back on the next visit.
  const [tipsAnswered, setTipsAnswered] = useState(false);
  const answerTips = useMutation<unknown, ApiError, boolean>({
    mutationFn: (on) => call(() => api.PUT("/api/v1/me/tips", { body: { on, asked: true } })),
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ["me"], exact: true });
      return queryClient.invalidateQueries({ queryKey: ["b", businessId, "home"], exact: true });
    },
  });
  // Warnings from creating the business, handed over by /onboarding/business; gone on reload.
  const state = useLocation().state as { warnings?: unknown } | null;
  const warnings = Array.isArray(state?.warnings) ? state.warnings.filter((w): w is string => typeof w === "string") : [];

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
        <Banner tone="error">{errorText(businesses.error)}</Banner>
      </main>
    );
  }
  if (!business) return <NotFound />;

  const data = home.data;
  const nudges = (data?.attention ?? []).map(asNudge).filter((n): n is Nudge => n !== null);
  const step = data
    ? nextStep({
        businessId,
        today,
        checklist: data.checklist.items,
        gstr1: filing ? gstr1 : null,
        build: build.data,
        fileTaken: changes.data ? changes.data.reference !== null && changes.data.same : null,
        canUpload: canViewUploads(business) && (invoicingOff || !noPlaces(places.data)),
        canInvoice: invoicing && !invoicingOff,
      })
    : null;
  const draftRows = invoicingOff ? [] : (drafts.data?.items ?? []); // a draft can't be finished while invoicing is off
  const docRows = docs.data?.documents ?? [];
  const totp = me.data && !me.data.user.totp_enabled && !notNowClicked && !totpSnoozed(me.data.user.totp_nudge_dismissed_at);
  const attentionCount = nudges.length + (draftRows.length > 0 ? 1 : 0) + (totp ? 1 : 0);
  const count = (n: number, more = false) => (n > 0 ? <span className="chip chip-warn num">{`${n}${more ? "+" : ""}`}</span> : null);

  const attention = (
    <div role="region" aria-label="Needs your attention">
      {attentionCount === 0 && <p className="hint pad">Nothing needs your attention right now.</p>}
      {nudges.map((n, i) => {
        const to = screenPath(n.href, businessId);
        return (
          <div key={`${n.key}-${i}`} className={`issue${n.severity === "block" ? " bad" : ""}`}>
            <span className="ic" aria-hidden="true">
              {n.severity === "info" ? "i" : "!"}
            </span>
            <div className="tx">
              <b>
                <span className="visually-hidden">{SEVERITY[n.severity]}: </span>
                {n.title}
              </b>
              {(n.detail || n.due) && (
                <span>
                  {n.detail}
                  {n.detail && n.due ? " · " : ""}
                  {n.due && `Due ${formatDate(n.due)}`}
                </span>
              )}
            </div>
            {to && (
              <Link className="btn btn-secondary btn-sm" to={to}>
                Fix this
              </Link>
            )}
          </div>
        );
      })}
      {draftRows.length > 0 && (
        <div className="issue">
          <span className="ic" aria-hidden="true">
            !
          </span>
          <div className="tx">
            <b>{drafts.data?.has_more ? "Draft invoices not finished" : draftRows.length === 1 ? "1 draft invoice not finished" : `${draftRows.length} draft invoices not finished`}</b>
          </div>
          <Link className="btn btn-secondary btn-sm" to={`/b/${businessId}/drafts`}>
            Open drafts
          </Link>
        </div>
      )}
      {totp && (
        <div className="issue">
          <span className="ic" aria-hidden="true">
            i
          </span>
          <div className="tx">
            <b>Protect your account with two-step sign-in</b>
          </div>
          <Link className="btn btn-secondary btn-sm" to={`/b/${businessId}/settings/security`}>
            Turn on
          </Link>
          <Button
            variant="link"
            className="btn-sm"
            onClick={() => {
              setNotNowClicked(true);
              notNow.mutate();
            }}
          >
            Not now
          </Button>
        </div>
      )}
      {data?.ask_tips && !tipsAnswered && (
        <div className="issue tips-ask">
          <span className="ic" aria-hidden="true">
            ?
          </span>
          <div className="tx">
            <b>{TIPS_ASK}</b> <span>{TIPS_ASK_NOTE}</span>
          </div>
          {([[true, "Yes, email me"], [false, "No thanks"]] as const).map(([on, label]) => (
            <Button
              key={label}
              variant="secondary"
              className="btn-sm"
              onClick={() => {
                setTipsAnswered(true);
                answerTips.mutate(on);
              }}
            >
              {label}
            </Button>
          ))}
        </div>
      )}
      {answerTips.isSuccess && (
        <p className="hint pad" role="status">
          {answerTips.variables ? "Thank you. Tips and offers are on." : "OK. We won't ask you again."}
        </p>
      )}
      {answerTips.isError && (
        <p className="hint pad" role="status">
          Your answer wasn't saved. You can turn tips and offers on or off in Settings.
        </p>
      )}
    </div>
  );

  const tabs: Tab[] = [{ label: <><span>Needs <span className="tab-long">your</span> attention</span> {count(attentionCount)}</>, panel: attention }];
  if (invoicing && !(invoicingOff && docRows.length === 0)) {
    tabs.push({
      label: "Recent invoices",
      panel: (
        <>
          {docs.error && <p className="hint pad">{errorText(docs.error)}</p>}
          {docs.isSuccess && docRows.length === 0 && <p className="hint pad">No invoices issued yet.</p>}
          {docRows.length > 0 && (
            <table className="products">
              <thead>
                <tr>
                  <th scope="col">Invoice</th>
                  <th scope="col">Buyer</th>
                  <th scope="col" className="r">
                    Total
                  </th>
                </tr>
              </thead>
              <tbody>
                {docRows.map((d) => (
                  <tr key={d.id}>
                    <td data-label="Invoice" className="num">
                      <Link to={`/b/${businessId}/documents/${d.id}`}>{d.doc_number}</Link> <span className="sub2">{formatDate(d.doc_date)}</span>
                      {d.cancel_reason && <span className="chip chip-bad"> Cancelled</span>}
                    </td>
                    <td data-label="Buyer">{d.counterparty_name ?? "—"}</td>
                    <td data-label="Total" className="r num">
                      {formatRupees(d.doc_total)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <div className="pager">
            <span />
            <Link to={`/b/${businessId}/documents`}>All issued invoices</Link>
          </div>
        </>
      ),
    });
  }
  if (invoicing && !invoicingOff) {
    tabs.push({
      label: <>Drafts {count(draftRows.length, drafts.data?.has_more)}</>,
      panel: (
        <>
          {drafts.error && <p className="hint pad">{errorText(drafts.error)}</p>}
          {drafts.isSuccess && draftRows.length === 0 && <p className="hint pad">No drafts.</p>}
          {draftRows.length > 0 && (
            <table className="products">
              <thead>
                <tr>
                  <th scope="col">Buyer</th>
                  <th scope="col">Date</th>
                  <th scope="col" className="r">
                    Total
                  </th>
                </tr>
              </thead>
              <tbody>
                {draftRows.map((d) => (
                  <tr key={d.id}>
                    <td data-label="Buyer">
                      <Link to={`/b/${businessId}/invoices/${d.id}`}>{buyerOf(d)}</Link>
                    </td>
                    <td data-label="Date" className="num">
                      {d.doc_date ? formatDate(d.doc_date) : "—"}
                    </td>
                    <td data-label="Total" className="r num">
                      {d.total ? formatRupees(d.total) : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <div className="pager">
            <span />
            <Link to={`/b/${businessId}/drafts`}>All drafts</Link>
          </div>
        </>
      ),
    });
  }

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page page-wide home">
        <p className="eyebrow">{new Date(`${today}T00:00:00Z`).toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long", year: "numeric", timeZone: "UTC" })}</p>
        <h1>
          {greeting(data?.greeting_name)}. <span className="muted">Here is where your business stands today.</span>
        </h1>
        <TaxpayerNotice businessId={business.business_id} />
        {warnings.length > 0 && (
          <Banner>
            <p>Your business is saved. Please check:</p>
            <ul>
              {[...new Set(warnings)].map((w) => (
                <li key={w}>{warningText(w)}</li>
              ))}
            </ul>
          </Banner>
        )}
        {home.isPending ? <Loading query={home} /> : filing && returns.isPending && <Loading query={returns} />}
        {home.error && (
          <Banner tone="error">
            {errorText(home.error)}{" "}
            <Button type="button" variant="link" onClick={() => home.refetch()}>
              Try again
            </Button>
          </Banner>
        )}
        {/* The grid waits for the filing dates too (#493): drawn first with no dates, the timeline grew when they
            came and pushed the panel below it down, a layout shift Lighthouse scored 0.19 on a phone. */}
        {data && step && !(filing && returns.isPending) && (
          <div className="homegrid">
            <NextStepCard step={step} overdue={step.kind === "gstr1" && gstr1Overdue} />
            <div>
              {filing && <Timeline today={today} rows={returns.data?.returns.filter((r) => r.status === "open" || r.status === "unlocked") ?? []} period={gstr1Next?.period_label} frequency={returns.data?.filing_frequency} figures={salesFigures(build.data)} figuresPeriod={gstr1?.period_label} />}
              <div className="panel">
                <Tabs tabs={tabs} current={tab} onChange={setTab} label="Home" />
              </div>
            </div>
          </div>
        )}
      </main>
    </>
  );
}
