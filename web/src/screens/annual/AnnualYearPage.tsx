import { useState, type FormEvent } from "react";
import { useParams } from "react-router-dom";

import { errorText } from "../../api/errors";
import { canLockReturns, canUnlockReturns, canViewReturns } from "../../auth/roles";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { formatDate, formatDateTimeIst, todayIst } from "../../format/dates";
import { formatRate, formatRupees } from "../../format/money";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { Field } from "../../kit/Field";
import { Loading } from "../../kit/Loading";
import { NoAccess } from "../../kit/NoAccess";
import { NotFound } from "../../kit/NotFound";
import { PageHead } from "../../kit/PageHead";
import { RadioGroup } from "../../kit/RadioGroup";
import { MembersOnly } from "../../kit/SupportView";
import { TopBar } from "../../kit/TopBar";
import {
  useAnnualExcel,
  useAnnualYear,
  useDeclareTurnover,
  useKeepAnnualFiles,
  useMarkAnnualFiled,
  useMarkNotRequired,
  useReopenAnnual,
  type Band,
  type YearDetail,
} from "./useAnnual";

const STATUS: Record<YearDetail["months"][number]["gstr1"], { label: string; tone: string }> = {
  filed: { label: "Filed", tone: "chip-ok" },
  not_filed: { label: "Not filed", tone: "chip-warn" },
  not_in_kartaa: { label: "Not in Kartaa", tone: "" },
  upcoming: { label: "Not yet", tone: "" },
};
const MAPPING: Record<YearDetail["worksheet"]["mapping_status"], string | null> = {
  provisional: "Check each figure against the portal's auto-filled value",
  expert_confirmed: null,
  ca_confirmed: null,
};
const EVENT: Record<YearDetail["history"][number]["kind"], string> = {
  turnover_declared: "Turnover answered",
  filed: "Marked as filed",
  not_required: "Recorded as not required",
  reopened: "Reopened",
};
type Choice = Band | "unsure";

/** "20000000" as "Rs 2 crore" when it is whole crores, else as rupees. Shown from the string alone, never through a float. */
export function limitText(limit: string): string {
  const m = /^(\d+)0{7}(?:\.0+)?$/.exec(limit);
  return m ? `Rs ${m[1]} crore` : formatRupees(limit);
}

/**
 * One financial year's annual return (#706, mocks annual-return v1, screens 2 to 4): do you need to file, are the year's
 * returns filed, the worksheet to compare with the portal, and recording what was done. Behind the switch
 * `filing.gstr9.enabled`: while it is off the server answers 404 and this screen is the not-found page.
 */
export function AnnualYearPage() {
  const { businessId = "", fy = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const allowed = Boolean(business && canViewReturns(business));
  const year = useAnnualYear(businessId, fy, allowed);

  if (businesses.isPending || (allowed && year.isPending)) {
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
  if (!allowed) return <NoAccess businessId={businessId} />;
  if (year.error?.status === 404) return <NotFound />;
  const y = year.data;

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page page-wide">
        <PageHead
          crumbs={[{ label: "GST filing", to: `/b/${businessId}/filing` }, { label: "Annual return", to: `/b/${businessId}/annual-returns` }, { label: fy }]}
          title={`Annual return for ${fy}`}
          sub={y ? `GSTIN ${y.gstin} · Due ${formatDate(y.due_date)}, unless the government extends it` : undefined}
        />
        {year.error && <Banner tone="error">{errorText(year.error)}</Banner>}
        {y && (
          <>
            <NeedToFile businessId={businessId} y={y} canRecord={canLockReturns(business.role)} />
            <Months y={y} />
            <Worksheet businessId={businessId} y={y} />
            <Outcome businessId={businessId} y={y} canRecord={canLockReturns(business.role)} canReopen={canUnlockReturns(business.role)} />
            {y.files && <Files businessId={businessId} y={y} files={y.files} canChange={canLockReturns(business.role)} />}
          </>
        )}
      </main>
    </>
  );
}

function NeedToFile({ businessId, y, canRecord }: { businessId: string; y: YearDetail; canRecord: boolean }) {
  const declare = useDeclareTurnover(businessId, y.fy);
  const [choice, setChoice] = useState<Choice | "">(y.turnover_band ?? "");
  const limit = y.exempt_limit === null ? null : limitText(y.exempt_limit);
  const open = canRecord && y.year_over && !y.outcome;
  return (
    <section className="panel" aria-labelledby="ar-need">
      <div className="panel-h">
        <h2 id="ar-need">1. Do you need to file?</h2>
      </div>
      <div className="pad">
        {limit === null ? (
          <p>Kartaa has no turnover exemption on file for {y.fy}. From FY 2024-25, a business whose total turnover in the year was up to Rs 2 crore need not file GSTR-9 (Notification 15/2025-CT); for earlier years, check the notification for that year.</p>
        ) : (
          <>
            <p>
              The government has said that a business whose total turnover in the year was up to {limit} need not file GSTR-9.{" "}
              {!y.exempt_limit_confirmed && <span className="chip chip-warn">We have not checked this against the notification</span>}
            </p>
            <p className="hint">Total turnover means all sales of every GSTIN on your PAN, across India, including exempt sales and exports, without the GST.</p>
          </>
        )}
        <p>
          Taxable value in the returns you filed in Kartaa for this GSTIN: <strong className="num">{formatRupees(y.worksheet.held_taxable_value)}</strong>, from{" "}
          {y.worksheet.gstr1_counted} GSTR-1 {y.worksheet.gstr1_counted === 1 ? "return" : "returns"}.
        </p>
        <p className="hint">Kartaa cannot see your other GSTINs, exempt sales, or months you filed elsewhere.</p>
        {limit !== null && !y.year_over && <p className="hint">You can answer this once the year is over, after {formatDate(y.year_end)}.</p>}
        {limit !== null && y.year_over && !open && y.turnover_band && (
          <p>
            Your answer: <strong>{y.turnover_band === "up_to_limit" ? `up to ${limit}` : `above ${limit}`}</strong>.
          </p>
        )}
        {limit !== null && open && (
          <form
            onSubmit={(e: FormEvent) => {
              e.preventDefault();
              if (choice === "up_to_limit" || choice === "above_limit") declare.mutate(choice);
            }}
          >
            <RadioGroup<Choice>
              legend={`Your total turnover for ${y.fy}`}
              name="turnover"
              value={choice}
              onChange={setChoice}
              options={[
                { value: "up_to_limit", label: `My total turnover was up to ${limit}.`, sub: "You may not need to file. You can record “Not required” below, and still use the worksheet if you choose to file." },
                { value: "above_limit", label: `My total turnover was above ${limit}.`, sub: "You need to file GSTR-9. Use the worksheet below." },
                { value: "unsure", label: "I am not sure.", sub: "Add up the sales of every GSTIN on your PAN for the year, then answer. Nothing is recorded." },
              ]}
            />
            {declare.error && <Banner tone="error">{errorText(declare.error)}</Banner>}
            <Button type="submit" busy={declare.isPending} disabled={choice === "" || choice === "unsure" || choice === y.turnover_band}>
              Save my answer
            </Button>
            {y.turnover_band && choice === y.turnover_band && <span className="hint" style={{ marginLeft: 12 }}>Saved.</span>}
          </form>
        )}
      </div>
    </section>
  );
}

function Months({ y }: { y: YearDetail }) {
  return (
    <section className="panel" aria-labelledby="ar-months">
      <div className="panel-h">
        <h2 id="ar-months">2. Are the year's returns filed?</h2>
      </div>
      <div className="pad">
        <p className="hint">The portal lets you file GSTR-9 only after every GSTR-1 and GSTR-3B of the year is filed. Only returns marked filed in Kartaa are counted below.</p>
        <div className="tablewrap" tabIndex={0} role="region" aria-label="The year's months">
          <table className="rowcards ltable">
            <thead>
              <tr>
                <th scope="col">Month</th>
                <th scope="col">GSTR-1</th>
                <th scope="col">GSTR-3B</th>
              </tr>
            </thead>
            <tbody>
              {y.months.map((m) => (
                <tr key={m.month}>
                  <th scope="row" data-label="Month">{m.label}</th>
                  <td data-label="GSTR-1">
                    <span className={`chip ${STATUS[m.gstr1].tone}`}>{STATUS[m.gstr1].label}</span>
                    {m.iff_filed && <span className="sub2">IFF filed</span>}
                  </td>
                  <td data-label="GSTR-3B">
                    <span className={`chip ${STATUS[m.gstr3b].tone}`}>{STATUS[m.gstr3b].label}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {(y.not_counted.length > 0 || y.worksheet.gstr3b_without_worksheet.length > 0) && (
          <Banner tone="warn">
            <strong>Not counted in the worksheet.</strong> Their figures are left out, not estimated. Add them from the portal.
            <ul>
              {y.not_counted.map((t) => (
                <li key={t}>{t}</li>
              ))}
              {y.worksheet.gstr3b_without_worksheet.map((p) => (
                <li key={p}>{p} GSTR-3B was marked filed with no worksheet in Kartaa</li>
              ))}
            </ul>
          </Banner>
        )}
      </div>
    </section>
  );
}

const money = (v: string | null | undefined) => (v === null || v === undefined ? "" : formatRupees(v));

function Worksheet({ businessId, y }: { businessId: string; y: YearDetail }) {
  const excel = useAnnualExcel(businessId, y.fy);
  const w = y.worksheet;
  const note = MAPPING[w.mapping_status];
  return (
    <section className="panel" aria-labelledby="ar-sheet">
      <div className="panel-h">
        <h2 id="ar-sheet">3. Worksheet</h2>
        <MembersOnly>
          <Button variant="secondary" className="btn-sm" busy={excel.isPending} onClick={() => excel.mutate()}>
            Download Excel
          </Button>
        </MembersOnly>
      </div>
      <div className="pad">
        <p>
          The portal fills most of GSTR-9 for you from your filed returns. Compare these figures with the portal's. A difference means a month was filed
          differently from what Kartaa holds. {note && <span className="chip chip-warn">{note}</span>}
        </p>
        {excel.error && <Banner tone="error">{errorText(excel.error)}</Banner>}
      </div>
      <div className="tablewrap" tabIndex={0} role="region" aria-label="GSTR-9 tables">
        <table className="rowcards ltable">
          <thead>
            <tr>
              <th scope="col">GSTR-9 table</th>
              <th scope="col" className="r">Taxable value</th>
              <th scope="col" className="r">IGST</th>
              <th scope="col" className="r">CGST</th>
              <th scope="col" className="r">SGST</th>
              <th scope="col" className="r">Cess</th>
              <th scope="col">From</th>
            </tr>
          </thead>
          <tbody>
            {w.lines.map((ln) => (
              <tr key={ln.code}>
                <th scope="row" data-label="GSTR-9 table">
                  <strong>{ln.code}</strong> {ln.label}
                </th>
                <td data-label="Taxable value" className="r num">{money(ln.taxable_value)}</td>
                <td data-label="IGST" className="r num">{money(ln.igst)}</td>
                <td data-label="CGST" className="r num">{money(ln.cgst)}</td>
                <td data-label="SGST" className="r num">{money(ln.sgst)}</td>
                <td data-label="Cess" className="r num">{money(ln.cess)}</td>
                <td data-label="From" style={{ whiteSpace: "nowrap" }}>{ln.returns === 0 ? "None" : `${ln.source === "GSTR1" ? "GSTR-1" : "GSTR-3B"}, ${ln.returns} filed`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="pad">
        <h3 id="ar-hsn">Table 17: HSN summary of your sales</h3>
        <p className="hint">The portal does not fill this table and will not compute your return without it. Type these rows on the portal.</p>
      </div>
      {w.hsn.length === 0 ? (
        <p className="empty">No HSN rows yet: no GSTR-1 of this year is marked filed in Kartaa.</p>
      ) : (
        <div className="tablewrap" tabIndex={0} role="region" aria-labelledby="ar-hsn">
          <table className="rowcards ltable">
            <thead>
              <tr>
                <th scope="col">HSN</th>
                <th scope="col">Unit</th>
                <th scope="col" className="r">Rate</th>
                <th scope="col" className="r">Quantity</th>
                <th scope="col" className="r">Taxable value</th>
                <th scope="col" className="r">IGST</th>
                <th scope="col" className="r">CGST</th>
                <th scope="col" className="r">SGST</th>
                <th scope="col" className="r">Cess</th>
              </tr>
            </thead>
            <tbody>
              {w.hsn.map((h) => (
                <tr key={`${h.hsn}|${h.uqc}|${h.rate}`}>
                  <th scope="row" data-label="HSN" className="num">{h.hsn}</th>
                  <td data-label="Unit">{h.uqc}</td>
                  <td data-label="Rate" className="r num">{formatRate(h.rate)}</td>
                  <td data-label="Quantity" className="r num">{h.quantity}</td>
                  <td data-label="Taxable value" className="r num">{money(h.taxable_value)}</td>
                  <td data-label="IGST" className="r num">{money(h.igst)}</td>
                  <td data-label="CGST" className="r num">{money(h.cgst)}</td>
                  <td data-label="SGST" className="r num">{money(h.sgst)}</td>
                  <td data-label="Cess" className="r num">{money(h.cess)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="pad">
        <h3>Fill these on the portal</h3>
        <p className="hint">Kartaa does not hold these.</p>
        <ul>
          {w.not_built.map((n) => (
            <li key={n.tables}>
              <strong>Table {n.tables}:</strong> {n.reason}
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}

function Outcome({ businessId, y, canRecord, canReopen }: { businessId: string; y: YearDetail; canRecord: boolean; canReopen: boolean }) {
  const filed = useMarkAnnualFiled(businessId, y.fy);
  const notRequired = useMarkNotRequired(businessId, y.fy);
  const reopen = useReopenAnnual(businessId, y.fy);
  const [filedOn, setFiledOn] = useState("");
  const [arn, setArn] = useState("");
  const [reopening, setReopening] = useState(false);
  const [reason, setReason] = useState("");
  const gaps = y.not_counted.length;
  const limit = y.exempt_limit === null ? null : limitText(y.exempt_limit);
  const o = y.outcome;
  return (
    <section className="panel" aria-labelledby="ar-outcome">
      <div className="panel-h">
        <h2 id="ar-outcome">4. Record what you did</h2>
      </div>
      <div className="pad">
        {o && (
          <>
            <Banner tone="info">
              {o.kind === "filed" ? (
                <>
                  <strong>Filed on {o.filed_on ? formatDate(o.filed_on) : ""}</strong> · ARN <span className="num">{o.arn}</span> · recorded{" "}
                  {formatDateTimeIst(o.recorded_at)}.
                </>
              ) : (
                <>
                  <strong>Not required</strong> · turnover up to {limit ?? "the limit"}, as you stated · recorded {formatDateTimeIst(o.recorded_at)}.
                </>
              )}
            </Banner>
            {canReopen && !reopening && (
              <Button variant="secondary" onClick={() => setReopening(true)}>
                Reopen
              </Button>
            )}
            {canReopen && reopening && (
              <form
                onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  reopen.mutate(reason, { onSuccess: () => { setReopening(false); setReason(""); } });
                }}
              >
                <Field label="Why are you reopening this year?" hint="The record above stays in the history." value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} required />
                {reopen.error && <Banner tone="error">{errorText(reopen.error)}</Banner>}
                <Button type="submit" busy={reopen.isPending} disabled={reason.trim() === ""}>
                  Reopen this year
                </Button>{" "}
                <Button type="button" variant="secondary" onClick={() => setReopening(false)}>
                  Cancel
                </Button>
              </form>
            )}
          </>
        )}
        {!o && !y.year_over && <p>You can record this once the year is over, after {formatDate(y.year_end)}.</p>}
        {!o && y.year_over && !canRecord && <p>Nothing is recorded for this year yet.</p>}
        {!o && y.year_over && canRecord && (
          <div className="ar-cards">
            <form
              className="ar-card"
              aria-labelledby="ar-filed"
              onSubmit={(e: FormEvent) => {
                e.preventDefault();
                filed.mutate({ filed_on: filedOn, arn });
              }}
            >
              <h3 id="ar-filed">I filed GSTR-9</h3>
              <Field label="Date you filed" type="date" value={filedOn} max={todayIst()} onChange={(e) => setFiledOn(e.target.value)} required />
              <Field label="ARN the portal gave you" value={arn} onChange={(e) => setArn(e.target.value)} maxLength={32} required />
              {gaps > 0 && (
                <Banner tone="warn">
                  {gaps} {gaps === 1 ? "item of this year is" : "items of this year are"} not marked filed in Kartaa (see step 2). You can still record this.
                </Banner>
              )}
              {filed.error && <Banner tone="error">{errorText(filed.error)}</Banner>}
              <Button type="submit" busy={filed.isPending} disabled={filedOn === "" || arn.trim() === ""}>
                Mark as filed
              </Button>
            </form>
            {limit !== null && (
              <div className="ar-card" role="group" aria-labelledby="ar-notreq">
                <h3 id="ar-notreq">I do not need to file</h3>
                {y.turnover_band === "up_to_limit" ? (
                  <>
                    <p>
                      You confirm that your total turnover for {y.fy} was up to {limit}. This is your statement; Kartaa has not checked it.
                    </p>
                    {notRequired.error && <Banner tone="error">{errorText(notRequired.error)}</Banner>}
                    <Button busy={notRequired.isPending} onClick={() => notRequired.mutate()}>
                      Record “Not required”
                    </Button>
                  </>
                ) : (
                  <p className="hint">First answer in step 1 that your total turnover was up to {limit}.</p>
                )}
              </div>
            )}
          </div>
        )}
        {y.history.length > 0 && (
          <details style={{ marginTop: 16 }}>
            <summary>History for this year ({y.history.length})</summary>
            <ul>
              {y.history.map((e) => (
                <li key={e.seq}>
                  {formatDateTimeIst(e.at)}: {EVENT[e.kind]}
                  {e.kind === "turnover_declared" && limit && ` (${e.turnover_band === "up_to_limit" ? "up to" : "above"} ${limit})`}
                  {e.kind === "filed" && e.filed_on && ` on ${formatDate(e.filed_on)}, ARN ${e.arn}`}
                  {e.kind === "reopened" && e.reason && `: ${e.reason}`}
                </li>
              ))}
            </ul>
          </details>
        )}
        <p className="hint" style={{ marginTop: 16 }}>
          Keep your own copies of bills and reports for 72 months after the due date. That duty is yours under the GST law whether or not you file.
        </p>
      </div>
    </section>
  );
}

const fileCount = (n: number) => (n === 1 ? "1 file" : `${n} files`);

/**
 * The year's uploaded files (docs/ANNUAL_RETURN.md section 8): how many Kartaa stores, when they will be deleted, and the
 * "keep my files" choice. Shown only while the server sends `files` (deleting after the annual return is switched on).
 */
function Files({ businessId, y, files, canChange }: { businessId: string; y: YearDetail; files: NonNullable<YearDetail["files"]>; canChange: boolean }) {
  const keep = useKeepAnnualFiles(businessId, y.fy);
  const n = fileCount(files.count);
  return (
    <section className="panel" aria-labelledby="ar-files">
      <div className="panel-h">
        <h2 id="ar-files">Files you uploaded in {y.fy}</h2>
      </div>
      <div className="pad">
        {files.deleted > 0 && files.deleted_on && (
          <p>
            Kartaa deleted {fileCount(files.deleted)} of this year on {formatDate(files.deleted_on)}. Your returns and figures were not changed.
          </p>
        )}
        {files.count === 0 && <p>Kartaa stores no uploaded files for this year.</p>}
        {files.count > 0 && files.keep && (
          <Banner tone="info">
            <strong>Kartaa is keeping {n} for this year, as you asked.</strong> A file is still removed two years after it was uploaded, so keep your own copies.
          </Banner>
        )}
        {files.count > 0 && !files.keep && files.delete_on && (
          <Banner tone="warn">
            <strong>
              Kartaa will delete {n} on {formatDate(files.delete_on)}.
            </strong>{" "}
            These are the files uploaded in this year. Your invoices, returns and figures stay. The owners get an email first, and a last one 7 days before. Download any
            file you still need.
          </Banner>
        )}
        {files.count > 0 && !files.keep && !files.delete_on && (
          <p>
            Kartaa stores {n} for this year. They are deleted only after you record this year's annual return in step 4, and not before 30 days after its due date.
            Until then a file is kept for two years from the day it was uploaded.
          </p>
        )}
        {keep.error && <Banner tone="error">{errorText(keep.error)}</Banner>}
        {canChange && files.count > 0 && !files.keep && (
          <Button variant="secondary" busy={keep.isPending} onClick={() => keep.mutate(true)}>
            Keep my files
          </Button>
        )}
        {canChange && files.keep && (
          <>
            <Button variant="secondary" busy={keep.isPending} onClick={() => keep.mutate(false)}>
              Allow Kartaa to delete them
            </Button>
            <p className="hint">If you allow it, the 30 days and both emails start again from that day.</p>
          </>
        )}
      </div>
    </section>
  );
}
