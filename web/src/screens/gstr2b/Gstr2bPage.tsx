import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { errorText } from "../../api/errors";
import { canUpload, canViewPurchases } from "../../auth/roles";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { Banner } from "../../kit/Banner";
import { EmptyState } from "../../kit/EmptyState";
import { Loading } from "../../kit/Loading";
import { NoAccess } from "../../kit/NoAccess";
import { NotFound } from "../../kit/NotFound";
import { PageHead } from "../../kit/PageHead";
import { TopBar } from "../../kit/TopBar";
import { formatDate, formatDateTimeIst } from "../../format/dates";
import { formatRupees } from "../../format/money";
import { useGstr2bOverview, useGstr2bReport, useSendGstr2b, type Bill, type Report, type Result } from "./useGstr2b";
import { FilePicker } from "../../kit/FilePicker";
import { FILE_MAX, fileProblem } from "../../kit/limits";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** "2026-07" as "Jul 2026". */
export const periodName = (p: string) => `${MONTHS[Number(p.slice(5, 7)) - 1] ?? p.slice(5, 7)} ${p.slice(0, 4)}`;

export const STATUS: Record<Result["status"], { label: string; tone: "ok" | "warn" | "bad" | "info" }> = {
  matched: { label: "Matched", tone: "ok" },
  date_differs: { label: "Date differs", tone: "warn" },
  amounts_differ: { label: "Amounts differ", tone: "warn" },
  possible: { label: "Possible match", tone: "info" },
  only_in_2b: { label: "Only in GSTR-2B", tone: "bad" },
  itc_not_available: { label: "ITC not available", tone: "bad" },
};

/** What to do on the portal's IMS, worded from the GST CA expert's answer (#597). Kartaa only suggests. */
export const IMS: Record<Result["ims"], string> = {
  accept: "Accept. If you leave it, No action also counts as accepted when GSTR-2B is made on the 14th.",
  accept_if_same: "Accept if it is the same bill, and ask the supplier to correct the date.",
  accept_lower:
    "GSTR-2B shows less tax than your bill. You can claim only the GSTR-2B figure for now; ask the supplier to amend it, and claim the rest when it shows (until 30 November after the year).",
  pending_higher:
    "Keep pending and ask the supplier to correct it. If you accept, you still claim only your bill's tax: lower 4(A)(5) or reverse the extra in 4(B)(2).",
  pending_tax_type: "Keep pending. One side charged IGST and the other CGST and SGST; ask the supplier which is right.",
  pending_find_bill:
    "Keep pending while you find the bill, then add it under Purchases. If you never bought this, Reject. Leaving it as No action claims its ITC.",
  check_number: "Check the number. If it is the same bill, correct the number in Kartaa or ask the supplier.",
  accept_credit: "Accept. Accepting a credit note lowers your ITC, as it should for a note you agreed.",
  ask_supplier_credit:
    "Ask the supplier about this note. Reject only a note that is wrong: rejecting puts the tax back on the supplier. Pending is not allowed for some notes.",
  no_ims_rcm: "Not in IMS: reverse charge. Pay the tax in GSTR-3B 3.1(d) before you claim it.",
  no_ims_itc: "Not in IMS. GSTR-2B shows no ITC for it: the place of supply is in the supplier's state, or the time limit has passed.",
};

const HEAD_NAME: Record<string, string> = { taxable_value: "Taxable", igst: "IGST", cgst: "CGST", sgst: "SGST", cess: "Cess", tax_type: "Tax type" };
const OTHER_NAME: Record<string, string> = { impg: "import", impgsez: "SEZ import", isd: "ISD", isda: "ISD amendment", ecom: "e-commerce", ecoma: "e-commerce amendment" };
type Filter = "look" | "matched" | "all";

/**
 * GSTR-2B matching (#597, mocks gstr2b v1): upload the GSTR-2B JSON from the portal, then see for each month which
 * supplier records match the confirmed purchase bills, what differs, what is missing on either side, the ITC at risk,
 * and what to do on IMS. Behind the switch `purchases.gstr2b.enabled`: while it is off the server answers 404 and this
 * screen is the not-found page. The month lives in the URL (`?period=`).
 */
export function Gstr2bPage() {
  const { businessId = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const allowed = Boolean(business && canViewPurchases(business));
  const overview = useGstr2bOverview(businessId, allowed);
  const send = useSendGstr2b(businessId);
  const [pickProblem, setPickProblem] = useState<string>();
  const periods = overview.data?.periods ?? [];
  const period = params.get("period") ?? periods[0]?.period ?? null;
  const report = useGstr2bReport(businessId, periods.some((p) => p.period === period) ? period : null);

  if (businesses.isPending || (allowed && overview.isPending)) {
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
  if (overview.error?.status === 404) return <NotFound />;
  const latestUpload = overview.data?.files[0];
  const reading = latestUpload && (latestUpload.status === "pending" || latestUpload.status === "received");

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page page-wide">
        <PageHead
          crumbs={[{ label: "Sell" }, { label: "Purchase invoices", to: `/b/${businessId}/purchases` }, { label: "GSTR-2B matching" }]}
          title="Match with GSTR-2B"
          sub="See which bills your suppliers reported, and what to do on the portal's IMS."
        />
        {overview.error && <Banner tone="error">{errorText(overview.error)}</Banner>}

        {canUpload(business.role) && (
          <section className="panel pad" aria-label="Upload">
            <div className="field upload-box">
              <label htmlFor="gstr2b-file">Choose your GSTR-2B JSON file</label>
              <FilePicker
                id="gstr2b-file"
                accept=".json,application/json"
                disabled={send.isPending}
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  e.target.value = "";
                  const wrong = file && fileProblem(file, { maxBytes: FILE_MAX.file, endings: [".json"], typeWords: "the GSTR-2B JSON file" });
                  setPickProblem(wrong || undefined);
                  if (file && !wrong) send.mutate(file, { onSuccess: () => setParams({}, { replace: true }) });
                }}
              />
              <p className="hint">
                On the GST portal: Services &gt; Returns &gt; Returns Dashboard &gt; GSTR-2B &gt; pick the month &gt; Download JSON. Upload it again after you
                recompute GSTR-2B.
              </p>
              {send.isPending && <p aria-busy="true">Sending…</p>}
              {reading && <p aria-busy="true">Reading {latestUpload.file_name}…</p>}
              {pickProblem && <Banner tone="error">{pickProblem}</Banner>}
              {send.error && <Banner tone="error">{errorText(send.error)}</Banner>}
              {latestUpload?.status === "rejected" && (
                <Banner tone="error">
                  {latestUpload.file_name}: {latestUpload.reject_message}
                </Banner>
              )}
            </div>
          </section>
        )}

        {periods.length === 0 ? (
          <section className="panel">
            <EmptyState title="No GSTR-2B uploaded yet">Upload one month's file to see which of your bills your suppliers reported.</EmptyState>
          </section>
        ) : (
          <section className="panel pad" aria-label="Months">
            <div className="g2b-periods" role="group" aria-label="Month">
              {periods.map((p) => (
                <button
                  key={p.period}
                  type="button"
                  className="fchip"
                  aria-pressed={p.period === period}
                  onClick={() => setParams({ period: p.period }, { replace: true })}
                >
                  {periodName(p.period)}
                </button>
              ))}
            </div>
            {periods
              .filter((p) => p.period === period)
              .map((p) => (
                <p key={p.period} className="sub2" style={{ margin: "8px 0 0" }}>
                  {periodName(p.period)}: <span className="num">{p.file.file_name}</span>, uploaded {formatDateTimeIst(p.file.created_at)}.
                  {p.file.generated_on && ` Made by the portal on ${formatDate(p.file.generated_on)}.`}
                  {p.replaced > 0 && ` ${p.replaced === 1 ? "An earlier upload" : `${p.replaced} earlier uploads`} for this month ${p.replaced === 1 ? "is" : "are"} replaced.`}
                </p>
              ))}
          </section>
        )}

        {report.isPending && period && periods.length > 0 && <Loading query={report} />}
        {report.error && <Banner tone="error">{errorText(report.error)}</Banner>}
        {report.data && <Matching businessId={businessId} report={report.data} />}
      </main>
    </>
  );
}

function Matching({ businessId, report }: { businessId: string; report: Report }) {
  const [filter, setFilter] = useState<Filter>("look");
  const shown = report.results.filter((r) => filter === "all" || (filter === "matched") === (r.status === "matched"));
  const others = Object.entries(report.file.other_counts);
  const otherCount = others.reduce((n, [, c]) => n + c, 0);
  const end = report.period;
  return (
    <>
      <div className="tiles" role="list" aria-label={`Summary for ${periodName(end)}`}>
        <Tile tone="ok" label="Matched" value={String(report.counts.matched)} />
        <Tile tone="warn" label="Need a look" value={String(report.counts.need_a_look)} />
        <Tile tone="bad" label="Only in GSTR-2B" value={String(report.counts.only_in_2b)} />
        <Tile tone="warn" label="Bills not in GSTR-2B" value={String(report.counts.missing)} />
        <Tile tone="bad" label="ITC at risk" value={formatRupees(report.at_risk)} />
      </div>
      <p className="banner banner-warn" style={{ marginTop: 12 }}>
        Kartaa only suggests. You act on the GST portal's IMS yourself. Reject only a record for a supply you didn't receive or that is wrong: a rejected record drops out of your recomputed GSTR-2B and gives no credit. Pending keeps it for later. Actions lock when you file GSTR-3B, and
        after the 14th you must recompute GSTR-2B for them to count.
        {otherCount > 0 &&
          ` ${otherCount} ${others.map(([k]) => OTHER_NAME[k] ?? k).join(", ")} record${otherCount === 1 ? "" : "s"} in this file ${otherCount === 1 ? "is" : "are"} not matched yet.`}
      </p>

      <section className="panel" aria-labelledby="g2b-records">
        <div className="panel-h">
          <h2 id="g2b-records">Supplier records in GSTR-2B</h2>
        </div>
        <div className="g2b-filters" role="group" aria-label="Show">
          {(
            [
              ["look", `Need a look · ${report.counts.need_a_look}`],
              ["matched", `Matched · ${report.counts.matched}`],
              ["all", `All · ${report.results.length}`],
            ] as const
          ).map(([k, label]) => (
            <button key={k} type="button" className="fchip" aria-pressed={filter === k} onClick={() => setFilter(k)}>
              {label}
            </button>
          ))}
        </div>
        {shown.length === 0 ? (
          <p className="empty">{filter === "look" ? "Nothing needs a look this month." : "No records here."}</p>
        ) : (
          <div className="tablewrap" tabIndex={0} role="region" aria-label="Supplier records">
            <table className="rowcards ltable g2b-table">
              <thead>
                <tr>
                  <th scope="col">Supplier</th>
                  <th scope="col">Document</th>
                  <th scope="col" className="r">
                    GSTR-2B tax
                  </th>
                  <th scope="col" className="r">
                    Your bill
                  </th>
                  <th scope="col">Result</th>
                  <th scope="col">On IMS</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((r) => (
                  <Row key={r.record.position} businessId={businessId} r={r} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="panel" aria-labelledby="g2b-missing">
        <div className="panel-h">
          <h2 id="g2b-missing">Your bills not in GSTR-2B</h2>
          {report.missing.length > 0 && <span className="chip chip-warn">{report.missing.length}</span>}
        </div>
        {report.missing.length === 0 ? (
          <p className="empty">Every bill you confirmed up to the end of {periodName(end)} is in a GSTR-2B you uploaded.</p>
        ) : (
          <>
            <div className="tablewrap" tabIndex={0} role="region" aria-label="Bills not in GSTR-2B">
              <table className="rowcards ltable g2b-table">
                <thead>
                  <tr>
                    <th scope="col">Supplier</th>
                    <th scope="col">Bill</th>
                    <th scope="col" className="r">
                      Tax on bill
                    </th>
                    <th scope="col">What to do</th>
                  </tr>
                </thead>
                <tbody>
                  {report.missing.map((b) => (
                    <tr key={`${b.kind}-${b.review_id}-${b.number}`}>
                      <td data-label="Supplier">
                        <span className="pname">{b.supplier_name ?? b.supplier_gstin}</span>
                        <div className="sub2 num">{b.supplier_gstin}</div>
                      </td>
                      <td data-label="Bill">
                        <BillLink businessId={businessId} bill={b} />
                        <div className="sub2">{formatDate(b.doc_date)}</div>
                        {b.kind !== "bill" && <div className="tags"><span className="chip">{b.kind === "credit" ? "Credit note" : "Debit note"}</span></div>}
                      </td>
                      <td data-label="Tax on bill" className="r num">{formatRupees(b.amounts.tax)}</td>
                      <td data-label="What to do" className="ims">Ask the supplier to file it in GSTR-1, GSTR-1A or IFF. Claim the credit in the month it shows.</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="empty">Bills dated up to the end of {periodName(end)}, from the previous financial year on, that are in none of the GSTR-2B files you uploaded.</p>
          </>
        )}
      </section>
    </>
  );
}

function Tile({ tone, label, value }: { tone: string; label: string; value: string }) {
  return (
    <div className={`tile ${tone}`} role="listitem">
      <div className="k">{label}</div>
      <div className="v">{value}</div>
    </div>
  );
}

function BillLink({ businessId, bill, text }: { businessId: string; bill: Bill; text?: string }) {
  return (
    // A note without a bill in Kartaa (#890) has no bill page: it is listed on Supplier notes.
    <Link className="num" to={bill.review_id ? `/b/${businessId}/purchase-invoices/${bill.review_id}` : `/b/${businessId}/purchase-notes`}>
      {text ?? bill.number}
    </Link>
  );
}

function Row({ businessId, r }: { businessId: string; r: Result }) {
  const rec = r.record;
  const tags = [
    rec.doc_type === "credit" && "Credit note",
    rec.doc_type === "debit" && "Debit note",
    rec.original_number && `Amended from ${rec.original_number}`,
    rec.reverse_charge && "Reverse charge",
  ].filter(Boolean) as string[];
  const s = STATUS[r.status];
  const differs = r.bill
    ? r.differs.filter((h) => h !== "tax_type").map((h) => {
        const key = h as "taxable_value" | "igst" | "cgst" | "sgst" | "cess";
        return `${HEAD_NAME[h]} ${formatRupees(rec.amounts[key])} vs ${formatRupees(r.bill!.amounts[key])}`;
      })
    : [];
  return (
    <tr>
      <td data-label="Supplier">
        <span className="pname">{rec.supplier_name ?? rec.supplier_gstin}</span>
        <div className="sub2 num">{rec.supplier_gstin}</div>
      </td>
      <td data-label="Document">
        <span className="num">{rec.doc_number}</span>
        <div className="sub2">{formatDate(rec.doc_date)}</div>
        {tags.length > 0 && (
          <div className="tags">
            {tags.map((t) => (
              <span key={t} className="chip">
                {t}
              </span>
            ))}
          </div>
        )}
        {(differs.length > 0 || r.differs.includes("tax_type")) && (
          <div className="sub2">
            <span className="diff">Differs</span> {[...differs, ...(r.differs.includes("tax_type") ? ["IGST against CGST and SGST"] : [])].join(" · ")}
          </div>
        )}
        {r.status === "date_differs" && r.bill && <div className="sub2">Your bill is dated {formatDate(r.bill.doc_date)}</div>}
      </td>
      <td data-label="GSTR-2B tax" className="r num">{formatRupees(rec.amounts.tax)}</td>
      <td data-label="Your bill" className="r">{r.bill ? <BillLink businessId={businessId} bill={r.bill} text={formatRupees(r.bill.amounts.tax)} /> : "—"}</td>
      <td data-label="Result">
        <span className={`chip chip-${s.tone}`}>{s.label}</span>
      </td>
      <td data-label="On IMS" className="ims">
        {r.status === "possible" && r.bill ? `Your bill ${r.bill.number} looks like this one. ` : ""}
        {IMS[r.ims]}
        {rec.original_number && " If the original is in another month's GSTR-2B, act on the original first."}
        {!rec.itc_available && rec.itc_reason && ` Portal reason code: ${rec.itc_reason}.`}
      </td>
    </tr>
  );
}
