import { Fragment, useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";

import { errorText } from "../../api/errors";
import { formatDate, previousFy, todayIst } from "../../format/dates";
import { canLockReturns, canViewReturns, canViewUploads, isSupport } from "../../auth/roles";
import { useFeatures } from "../../auth/useFeatures";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { Banner } from "../../kit/Banner";
import { TaxpayerNotice } from "../../kit/TaxpayerNotice";
import { Button } from "../../kit/Button";
import { Field } from "../../kit/Field";
import { Loading } from "../../kit/Loading";
import { NotFound } from "../../kit/NotFound";
import { MembersOnly } from "../../kit/SupportView";
import { TopBar } from "../../kit/TopBar";
import { noPlaces, useChannels } from "../uploads/useChannels";
import { currentReturn } from "./pick";
import { useReturns, type ReturnRow } from "./returns";
import { NoAccess } from "../../kit/NoAccess";
import { Pager } from "../../kit/Pager";
import { useReturnLinks } from "../../kit/useReturnLinks";
import { Code, LedgerHead, Panel } from "./ledger";
import { useMarkCompleted } from "./export";

const PLATFORMS: [string, string][] = [
  ["amazon", "Amazon"],
  ["flipkart", "Flipkart"],
  ["meesho", "Meesho"],
];

// R1 shows only these two forms (IFF and PMT-06 are not part of R1).
const FORMS: Record<string, string> = { GSTR1: "GSTR-1", GSTR3B: "GSTR-3B" };
const STATUS: Record<string, string> = {
  open: "Not filed",
  filed_locked: "Marked as filed",
  unlocked: "Reopened after filing",
  skipped: "Not required",
};
// Mock v13 tones: green once filed, amber when reopened or past its period, grey otherwise. Nothing here is red. A row
// past its due date asks whether it was filed outside Kartaa (#424).
const TONE: Record<string, string> = { filed_locked: "chip-ok", unlocked: "chip-warn", open: "", skipped: "" };

/**
 * One due date as the server sent it (#424, D-106): the date refdata holds for this return and the GSTIN's state, shown
 * whether or not our GST expert has confirmed the row yet. A null date (a GSTIN outside every state list) is never
 * guessed: the row says to check the GST portal, with the source the server cites when it is an https link.
 */
function DueDate({ row }: { row: ReturnRow }) {
  if (row.due_date) {
    return (
      <>
        <span className="num">{formatDate(row.due_date)}</span>
        <div className="sub2">Unless the government extends it</div>
      </>
    );
  }
  return (
    <>
      <span className="hint">No date available. Check on the GST portal.</span>
      {row.due_date_source_url && /^https:\/\//.test(row.due_date_source_url) && (
        <div className="sub2">
          <a href={row.due_date_source_url} target="_blank" rel="noreferrer noopener">
            Where this date comes from
          </a>
        </div>
      )}
    </>
  );
}

/** Open (or reopened) with its due date behind us: the row asks whether it was filed outside Kartaa (#424). */
export function pastDue(r: ReturnRow, today: string): boolean {
  return (r.status === "open" || r.status === "unlocked") && Boolean(r.due_date) && (r.due_date as string) < today;
}

/** The inline form under a past-due row: the date it was filed on the portal and the ARN, then the return is marked filed. */
function MarkCompleted({ businessId, row, columns, onDone }: { businessId: string; row: ReturnRow; columns: number; onDone: () => void }) {
  const [filedOn, setFiledOn] = useState("");
  const [arn, setArn] = useState("");
  const mark = useMarkCompleted(businessId, row.instance_id);
  const name = `${FORMS[row.form] ?? row.form} for ${row.period_label}`;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    mark.mutate({ filed_on: filedOn, arn: arn.trim() }, { onSuccess: onDone });
  };
  const fieldError = (field: string) => (mark.isError && mark.error.field === field ? errorText(mark.error) : undefined);
  return (
    <tr className="completing">
      <td colSpan={columns}>
        <form className="inline-form" onSubmit={submit} aria-label={`Mark ${name} as completed`}>
          <p className="hint">Filed {name} on the GST portal yourself? Tell us when and the ARN, and we mark it filed.</p>
          <Field label="Date you filed it" type="date" value={filedOn} min={row.period_end} max={todayIst()} onChange={(e) => setFiledOn(e.target.value)} error={fieldError("filed_on")} required />
          <Field label="ARN" value={arn} maxLength={32} onChange={(e) => setArn(e.target.value)} error={fieldError("arn")} required />
          {mark.isError && !mark.error.field && <Banner tone="error">{errorText(mark.error)}</Banner>}
          <div className="row-actions">
            <Button type="submit" className="btn-sm" busy={mark.isPending}>
              Mark as completed
            </Button>
            <button type="button" className="btn btn-secondary btn-sm" onClick={onDone}>
              Cancel
            </button>
          </div>
        </form>
      </td>
    </tr>
  );
}

/**
 * Deadlines a page at a time (mocks v16 one-screen rule): two periods a page, so a period's GSTR-1 and GSTR-3B always
 * show together (#410). A period with only one row (a lone open return from last year) takes a slot of its own.
 */
const PAGE = 2;

/** The rows grouped by period, in the server's order. */
function byPeriod(rows: ReturnRow[]): ReturnRow[][] {
  const groups: ReturnRow[][] = [];
  const at = new Map<string, number>();
  for (const r of rows) {
    const key = `${r.period_start}|${r.period_end}`;
    const i = at.get(key);
    if (i === undefined) {
      at.set(key, groups.length);
      groups.push([r]);
    } else groups[i].push(r);
  }
  return groups;
}

/**
 * The page to open on: the one holding the return to work on (#674), the same pick as Home and the sidebar's
 * GSTR-1 link: an overdue GSTR-1 first, then the one due next. On 9 December a monthly filer opens on November's
 * period, not December's, which is still running.
 */
function startPage(groups: ReturnRow[][], rows: ReturnRow[], today: string): number {
  const pick = currentReturn(rows, "GSTR1", today) ?? currentReturn(rows, "GSTR3B", today);
  const i = pick ? groups.findIndex((g) => g.includes(pick)) : -1;
  return i < 0 ? 0 : Math.floor(i / PAGE);
}

/**
 * /b/:id/filing (R1-M2; mocks v16 "Your GST filing"). The periods, due dates and statuses are the
 * server's; this screen keeps its order and shows the GSTR-1 and GSTR-3B rows only, a page at a time.
 */
export function FilingHomePage() {
  const { businessId = "" } = useParams();
  const businesses = useMyBusinesses();
  const features = useFeatures();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  // No `fy`: the server picks the current year, so "today" comes from it alone. Last year's is named from the one it answers with.
  const may = Boolean(business && canViewReturns(business)); // the list needs returns.view
  const now = useReturns(businessId, undefined, may);
  const before = useReturns(
    businessId,
    now.data ? previousFy(now.data.fy) : undefined,
    may && now.isSuccess && now.data.filing_frequency !== null,
  );
  const links = useReturnLinks(businessId, may);
  const [page, setPage] = useState<number | null>(null);
  const [completing, setCompleting] = useState<string | null>(null); // the past-due row whose "Mark as completed" form is open
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const open = params.get("open"); // the left menu's GSTR-1 or worksheet link before any list was loaded (#863)
  useEffect(() => {
    if (!now.data || (open !== "gstr1" && open !== "w3b")) return;
    const form = open === "gstr1" ? "GSTR1" : "GSTR3B";
    const pick = currentReturn(now.data.returns, form, todayIst());
    const base = `/b/${businessId}/filing`;
    navigate(pick ? `${base}/${pick.instance_id}${open === "w3b" ? "/worksheet" : ""}` : base, { replace: true });
  }, [now.data, open, businessId, navigate]);

  const channels = useChannels(businessId, Boolean(business && !isSupport(business)));

  if (businesses.isPending) {
    return (
      <main className="page" aria-busy="true">
        <Loading />
      </main>
    );
  }
  if (!business) return <NotFound />;
  if (!may) return <NoAccess businessId={businessId} />;

  const notSet = now.isSuccess && now.data.filing_frequency === null; // the server sends an empty list, not an error
  // Last year's rows only while something is still open there (a late March or Q4 return).
  const rows: ReturnRow[] = [
    ...(before.data?.returns.filter((r) => r.status === "open" || r.status === "unlocked") ?? []),
    ...(now.data?.returns ?? []),
  ].filter((r) => r.form in FORMS);
  const frequency = now.data?.filing_frequency;
  const today = todayIst();
  const groups = byPeriod(rows);
  const at = Math.min(page ?? startPage(groups, rows, today), Math.max(0, Math.ceil(groups.length / PAGE) - 1));
  const shownGroups = groups.slice(at * PAGE, at * PAGE + PAGE);
  const shown = shownGroups.flat();
  const support = isSupport(business);
  const lockable = canLockReturns(business.role);
  const columns = 5;
  const href = (r: ReturnRow) => (r.form === "GSTR1" ? `/b/${businessId}/filing/${r.instance_id}` : `/b/${businessId}/filing/${r.instance_id}/worksheet`);
  // One blue button on the screen: the GSTR-1 to work on next. Every other row has a plain one.
  const next = (r: ReturnRow) => r.instance_id === links.gstr1Id;

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page page-wide ledger">
        <LedgerHead
          trail={<span>GST filing</span>}
          title="Your GST filing"
          lead="We prepare your files and a step-by-step guide. You file on the GST portal yourself."
          actions={
            <>
              {features.annual_return && (
                <Link className="btn btn-secondary" to={`/b/${businessId}/annual-returns`}>
                  Annual return (GSTR-9)
                </Link>
              )}
              {!notSet && !support && (
                <Link className="btn btn-secondary" to={`/b/${businessId}/settings`}>
                  Change how often you file
                </Link>
              )}
            </>
          }
        />
        <TaxpayerNotice businessId={businessId} />
        {now.isPending && business && <Loading />}
        {notSet && (
          <Panel title="How often you file">
            <div className="pad">
              <MembersOnly instead={<p>Not chosen yet, so there are no deadlines to show.</p>}>
                <p>You haven't chosen how often you file yet.</p>
                <Link className="btn btn-primary" to={`/b/${businessId}/settings`}>
                  Choose your filing frequency
                </Link>
              </MembersOnly>
            </div>
          </Panel>
        )}
        {now.isError && <Banner tone="error">We couldn't load your deadlines. {errorText(now.error)}</Banner>}
        {now.isSuccess && !notSet && (
          <Panel title="Deadlines" aside={frequency && <span className="hint">{frequency === "quarterly" ? "Quarterly (QRMP) filer." : "Monthly filer."}</span>}>
            {rows.length === 0 ? (
              <p className="pad">No returns to show yet.</p>
            ) : (
              <>
                <div className="tablewrap">
                  <table className="lt deadlines">
                    <thead>
                      <tr>
                        <th scope="col">Period</th>
                        <th scope="col">Return</th>
                        <th scope="col">Due date</th>
                        <th scope="col">Status</th>
                        <th scope="col" className="r">
                          <span className="visually-hidden">Action</span>
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {shown.map((r) => {
                        const late = (r.status === "open" || r.status === "unlocked") && r.period_end < today;
                        const overdue = pastDue(r, today);
                        return (
                          <Fragment key={r.instance_id}>
                            <tr>
                              <td className="nowrap">
                                {r.period_label}
                                {/* A quarter says which months it covers; a month's name says it already. */}
                                {r.period_start.slice(0, 7) !== r.period_end.slice(0, 7) && (
                                  <div className="sub2 num">
                                    {formatDate(r.period_start)} to {formatDate(r.period_end)}
                                  </div>
                                )}
                              </td>
                              <td className="nowrap">
                                {FORMS[r.form]}
                                <Code>{r.form === "GSTR1" ? "Outward sales" : "Summary and tax"}</Code>
                              </td>
                              <td>
                                <DueDate row={r} />
                              </td>
                              <td>
                                <span className={`chip ${r.status === "open" ? (late ? "chip-warn" : "") : (TONE[r.status] ?? "")}`.trim()}>{STATUS[r.status] ?? r.status}</span>
                                {r.status === "filed_locked" && r.arn && <div className="sub2 num">ARN {r.arn}</div>}
                                {overdue && <div className="sub2">Due date passed</div>}
                                {overdue && lockable && completing !== r.instance_id && (
                                  <button type="button" className="btn btn-link btn-sm" onClick={() => setCompleting(r.instance_id)}>
                                    Filed outside Kartaa? Mark as completed
                                    <span className="visually-hidden">{` (${FORMS[r.form]}, ${r.period_label})`}</span>
                                  </button>
                                )}
                              </td>
                              <td className="r">
                                <Link className={`btn btn-sm ${next(r) ? "btn-primary" : "btn-secondary"}`} to={href(r)} aria-label={`${r.form === "GSTR1" ? (r.status === "filed_locked" ? "View GSTR-1" : "Open GSTR-1") : "Open the GSTR-3B worksheet"} for ${r.period_label}`}>
                                  {r.form === "GSTR1" ? (r.status === "filed_locked" ? "View" : "Open") : "Worksheet"}
                                </Link>
                              </td>
                            </tr>
                            {overdue && lockable && completing === r.instance_id && <MarkCompleted businessId={businessId} row={r} columns={columns} onDone={() => setCompleting(null)} />}
                          </Fragment>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
                {groups.length > PAGE && <Pager page={at} size={PAGE} shown={shownGroups.length} total={groups.length} noun="periods" onPage={setPage} />}
              </>
            )}
          </Panel>
        )}
        {now.isSuccess && !notSet && (
          <div className="grid2">
            {!support && (
              <Panel
                title="What you can add"
                aside={
                  canViewUploads(business) && !noPlaces(channels.data) && (
                    <Link className="btn btn-secondary btn-sm" to={`/b/${businessId}/uploads`}>
                      Upload your reports
                    </Link>
                  )
                }
              >
                <div className="kv">
                  <span>Platforms</span>
                  <span>
                    {channels.data
                      ? PLATFORMS.filter(([k]) => channels.data[k as "amazon" | "flipkart" | "meesho"]).map(([, n]) => n).join(", ") || (channels.data.answered ? "None" : "None chosen yet")
                      : channels.isError
                        ? "We couldn't load this."
                        : "…"}
                  </span>
                </div>
                <div className="kv">
                  <span>Invoices made elsewhere</span>
                  <span>{channels.data ? (channels.data.own_invoices ? "PDF and/or Excel" : "Not chosen") : "…"}</span>
                </div>
              </Panel>
            )}
            <Panel title="Due dates">
              <p className="pad hint">
                {frequency === "quarterly"
                  ? "GSTR-1 is due on the 13th of the month after the quarter. GSTR-3B is due on the 22nd or the 24th, by the state of your GSTIN."
                  : "GSTR-1 is due on the 11th and GSTR-3B on the 20th of the next month, in every state."}{" "}
                The government can extend a date; an extension shows here once we add it.<MembersOnly> Filed a return outside Kartaa? Mark it as completed on its row.</MembersOnly>
              </p>
            </Panel>
          </div>
        )}
      </main>
    </>
  );
}
