import { useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";

import { errorText, type ApiError } from "../../api/errors";
import { canViewReturns, isSupport } from "../../auth/roles";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { formatDateTimeIst } from "../../format/dates";
import { formatRupees } from "../../format/money";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { NotFound } from "../../kit/NotFound";
import { Tabs } from "../../kit/Tabs";
import { MembersOnly, useSupportView } from "../../kit/SupportView";
import { TopBar } from "../../kit/TopBar";
import { usePurchaseTax, useBuildWorksheet, useSaveEntries, useStartWorksheetPdf, useWorksheetExcel, useWorksheetPdfStatus, useWorksheet, type Outward, type PurchaseTax, type Worksheet } from "./worksheet";
import { HEAD_NAME, TABLES, typedHeads, type Head, type Table } from "./worksheetRows";
import { NoAccess } from "../../kit/NoAccess";
import { Loading } from "../../kit/Loading";
import { useReturnRow } from "./guideShared";
import { LedgerHead, Panel, amountOrDash, useTab } from "./ledger";
import { TEXT_MAX } from "../../kit/limits";

/** The server fills state/UT tax from central tax on those rows, so only the typed boxes are kept and sent back. */
const typedOnly = (entries: Record<string, string>) => {
  const out: Record<string, string> = {};
  for (const t of TABLES) for (const r of t.rows) for (const h of typedHeads(r)) { const v = entries[`${t.id}.${r.key}.${h}`]; if (v !== undefined) out[`${t.id}.${r.key}.${h}`] = v; }
  return out;
};

/** The Excel file holds the build and what was last saved; an unsaved box is not in it. */
function ExcelButton({ businessId, instanceId }: { businessId: string; instanceId: string }) {
  const excel = useWorksheetExcel(businessId, instanceId);
  return (
    <>
      <Button
        variant="secondary"
        className="btn-sm"
        busy={excel.isPending}
        title="The file has what you have saved, not boxes you are still typing in."
        onClick={() => excel.mutate(undefined, { onSuccess: (r) => window.location.assign(r.url) })}
      >
        Download as Excel
      </Button>
      {excel.isError && <Banner tone="error">{errorText(excel.error)}</Banner>}
    </>
  );
}

/** The PDF is made in the background: queued, rendering, then a 60-second link. It holds what was last saved too. */
function PdfButton({ businessId, instanceId }: { businessId: string; instanceId: string }) {
  const [jobId, setJobId] = useState<string | null>(null);
  const start = useStartWorksheetPdf(businessId, instanceId);
  const status = useWorksheetPdfStatus(businessId, instanceId, jobId);
  const s = status.data?.status;
  const working = start.isPending || (!status.isError && (s === "queued" || s === "rendering"));
  return (
    <>
      <Button variant="secondary" className="btn-sm" busy={working} onClick={() => start.mutate(undefined, { onSuccess: (r) => setJobId(r.job_id) })}>
        {working ? "Making the PDF…" : "Make a PDF"}
      </Button>
      {s === "ready" && status.data?.url && (
        <span className="hint">
          <a href={status.data.url}>Download the PDF</a> The link works for 60 seconds.
        </span>
      )}
      {start.isError && <Banner tone="error">We couldn't make the PDF. {errorText(start.error)}</Banner>}
      {(s === "failed" || status.isError) && <Banner tone="error">We couldn't make the PDF. Try again. Nothing was lost.</Banner>}
    </>
  );
}

const TAX_HEADS = ["igst", "cgst", "sgst", "cess"] as const;
const NOT_BUILT = "Not built from your uploads yet. Check it on the GST portal.";
const COLS: Head[] = ["taxable_value", "igst", "cgst", "sgst", "cess"];
const byId = (id: string) => TABLES.find((t) => t.id === id)!;

type Entry = {
  values: Record<string, string>;
  set: (name: string, v: string) => void;
  err: ApiError | null;
};

/** The label a box is read out with: the column and the row, as the portal names them. */
const boxLabel = (h: Head, rowLabel: string, copy?: boolean) => `${h === "cgst" && copy ? "Central Tax (State/UT Tax is the same)" : HEAD_NAME[h]}, ${rowLabel}`;

/** One typed row as table cells: a box per head the seller types; on a `copy` row the State/UT cell says it follows Central. */
function EntryCells({ table, rowKey, entry, cols }: { table: Table; rowKey: string; entry: Entry; cols: Head[] }) {
  const r = table.rows.find((x) => x.key === rowKey)!;
  const readOnly = useSupportView() !== undefined;
  const typed = typedHeads(r);
  return (
    <>
      {cols.map((h) => {
        const name = `${table.id}.${r.key}.${h}`;
        if (!r.heads.includes(h)) return <td key={h} className="r" />;
        if (!typed.includes(h)) {
          return (
            <td data-label={HEAD_NAME[h]} key={h} className="r sub2">
              Same as Central
            </td>
          );
        }
        const e = entry.err;
        const error = e?.field === name || (r.copy && h === "cgst" && e?.field === `${table.id}.${r.key}.sgst`) ? (e.fix ?? e.message) : undefined;
        return (
          <td data-label={HEAD_NAME[h]} key={h} className="r">
            <input maxLength={TEXT_MAX.amount}
              aria-label={boxLabel(h, r.label, r.copy)}
              inputMode="decimal"
              autoComplete="off"
              className="num"
              value={entry.values[name] ?? ""}
              readOnly={readOnly}
              onChange={(ev) => entry.set(name, ev.target.value)}
              aria-invalid={error ? true : undefined}
              aria-describedby={error ? `${name}-err` : undefined}
            />
            {error && (
              <div className="error" id={`${name}-err`}>
                {error}
              </div>
            )}
          </td>
        );
      })}
    </>
  );
}

function EntryTable({ tables, entry, cols = COLS, first = "Nature of supplies", foot }: { tables: Table[]; entry: Entry; cols?: Head[]; first?: string; foot?: ReactNode }) {
  return (
    <div className="tablewrap">
      <table className="rowcards lt dense ws">
        <thead>
          <tr>
            <th scope="col">{first}</th>
            {cols.map((h) => (
              <th scope="col" className="r" key={h}>
                {HEAD_NAME[h]}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {tables.flatMap((t) => [
            ...(tables.length > 1
              ? [
                  <tr key={t.id} className="grp">
                    <th scope="rowgroup" colSpan={cols.length + 1}>
                      {t.title}
                      {t.hint && <span className="sub2"> {t.hint}</span>}
                    </th>
                  </tr>,
                ]
              : []),
            ...t.rows.map((r) => (
              <tr key={`${t.id}.${r.key}`}>
                <th scope="row" className="rowname">
                  {r.label}
                </th>
                <EntryCells table={t} rowKey={r.key} entry={entry} cols={cols} />
              </tr>
            )),
          ])}
        </tbody>
        {foot}
      </table>
    </div>
  );
}

function Outward31({ o, entry }: { o: Outward | null; entry: Entry }) {
  const t31 = byId("t3_1");
  const fig = (h: Head, v: string | undefined) => <td data-label={HEAD_NAME[h]} className="r num">{o && v !== undefined ? amountOrDash(v) : "—"}</td>;
  return (
    <>
      {o && o.flags.length > 0 && (
        <Banner tone="warn">
          <b>Please check {o.flags.length === 1 ? "this" : `these ${o.flags.length}`}.</b> {o.flags.map((f) => f.text).join(" ")}
        </Banner>
      )}
      <Panel title="3.1 Outward supplies, from your invoices" aside={o && <span className="hint">Build {o.version}, made {formatDateTimeIst(o.built_at)}. From {o.taxable_refs.length} source {o.taxable_refs.length === 1 ? "row" : "rows"}.</span>}>
        <div className="tablewrap">
          <table className="rowcards lt dense ws">
            <thead>
              <tr>
                <th scope="col">Nature of supplies</th>
                {COLS.map((h) => (
                  <th scope="col" className="r" key={h}>
                    {HEAD_NAME[h]}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row" className="rowname">
                  (a) Outward taxable supplies (other than zero rated, nil rated and exempted)
                </th>
                {fig("taxable_value", o?.taxable.taxable_value)}
                {fig("igst", o?.taxable.igst)}
                {fig("cgst", o?.taxable.cgst)}
                {fig("sgst", o?.taxable.sgst)}
                {fig("cess", o?.taxable.cess)}
              </tr>
              <tr>
                <th scope="row" className="rowname">
                  (c) Other outward supplies (nil rated, exempted) <span className="sub2">Your 0% sales. Exempt sales are not built yet: add them on the portal.</span>
                </th>
                {fig("taxable_value", o?.nil_exempt ?? "0")}
                <td colSpan={COLS.length - 1} className="sub2" />
              </tr>
              <tr>
                <th scope="row" className="rowname">
                  (b) Zero rated, (e) non-GST
                </th>
                <td colSpan={COLS.length} className="sub2">
                  {NOT_BUILT}
                </td>
              </tr>
              {t31.rows.map((r) => (
                <tr key={r.key}>
                  <th scope="row" className="rowname">
                    {r.label} <span className="sub2">Type it. We do not work it out.</span>
                  </th>
                  <EntryCells table={t31} rowKey={r.key} entry={entry} cols={COLS} />
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="pad hint">3.1.1 Supplies notified under section 9(5): check on the GST portal.</p>
      </Panel>
    </>
  );
}

function Inter32({ o }: { o: Outward | null }) {
  return (
    <Panel title="3.2 Inter-state supplies to unregistered buyers">
      {!o ? (
        <p className="pad">The outward supplies have not been built yet.</p>
      ) : o.inter_state.length === 0 ? (
        <p className="pad">No inter-state supplies to unregistered buyers in this period.</p>
      ) : (
        <div className="tablewrap">
          <table className="rowcards lt">
            <thead>
              <tr>
                <th scope="col">Place of supply</th>
                <th scope="col" className="r">
                  Taxable value
                </th>
                <th scope="col" className="r">
                  Integrated Tax
                </th>
              </tr>
            </thead>
            <tbody>
              {o.inter_state.map((r) => (
                <tr key={r.pos_state_code}>
                  <td data-label="Place of supply">State code {r.pos_state_code}</td>
                  <td data-label="Taxable value" className="r num">{formatRupees(r.unregistered_taxable)}</td>
                  <td data-label="Integrated Tax" className="r num">{formatRupees(r.unregistered_igst)}</td>
                </tr>
              ))}
              <tr>
                <td data-label="Place of supply">
                  <b>Total</b>
                </td>
                <td data-label="Taxable value" className="r num">
                  <b>{formatRupees(o.inter_state_taxable)}</b>
                </td>
                <td data-label="Integrated Tax" className="r num">
                  <b>{formatRupees(o.inter_state_igst)}</b>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

/** What the seller types, across the tabs. The boxes keep what was typed, also when someone else has saved in the meantime. */
const SECTION_NAME: Record<string, string> = { resale: "Goods I'll sell", business_use: "Setup and business use", marketplace_fees: "Marketplace fees" };
const REASON_SHORT: Record<string, string> = { reverse_charge: "Reverse charge", other_state_cgst_sgst: "CGST and SGST from another state", no_tax: "No tax on the bill" };
const isZero = (v: string) => /^\s*0*(\.0*)?\s*$/.test(v);
const NOTE_NAME: Record<string, string> = { credit: "Credit notes from suppliers (taken off)", debit: "Debit notes from suppliers (added)" };

/**
 * Tax on the purchase bills confirmed for this period (#546, D-129), by the date the goods arrived (else the bill date,
 * #550), for 4(A)(5) "All other ITC". Reference only: "Copy into 4(A)(5)" fills those boxes on the 4(A) tab, and nothing counts until the person saves. Bills kept out
 * (reverse charge, CGST and SGST from another state, no tax) are listed with the reason. Wording from the GST CA expert.
 */
const G2B_NAME: Record<string, string> = {
  matched: "In GSTR-2B, bill in Kartaa",
  no_bill: "In GSTR-2B, no bill in Kartaa (keep a copy)",
  debit: "Debit notes from suppliers (added)",
  credit: "Credit notes from suppliers (taken off)",
  not_received: "Not in 4(A)(5): goods not received yet",
  not_in_2b: "Not in 4(A)(5): your bills not in GSTR-2B",
  not_available: "Not in 4(A)(5): ITC not available",
  reverse_charge: "Not in 4(A)(5): reverse charge",
  amendment: "Not added: amended documents",
};
const monthName = (p: string) => new Date(`${p}-01T00:00:00`).toLocaleDateString("en-IN", { month: "short", year: "numeric" });

/**
 * 4(A)(5) from the period's GSTR-2B (#889): what the 2B makes available, with the seller's bills as the check. Credit
 * notes are taken off; lines left out are listed with the reason. Shown above the bills once a GSTR-2B is uploaded.
 */
function FromGstr2b({ g2b }: { g2b: NonNullable<PurchaseTax["gstr2b"]> }) {
  const rows = [...g2b.counted, ...g2b.listed];
  return (
    <div className="tablewrap" tabIndex={0} role="region" aria-label="From your GSTR-2B for 4(A)(5)">
      <table className="rowcards ltable">
        <thead>
          <tr>
            <th scope="col">From your GSTR-2B ({g2b.periods.map(monthName).join(", ")})</th>
            {TAX_HEADS.map((h) => (
              <th scope="col" className="r" key={h}>
                {HEAD_NAME[h]}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((g) => (
            <tr key={g.key}>
              <th scope="row" className="rowname">
                {G2B_NAME[g.key] ?? g.key}{" "}
                <span className="sub2">
                  {g.count}: {g.refs.join(", ")}
                </span>
                <span className="sub2 g2b-why">{g.text}</span>
              </th>
              {TAX_HEADS.map((h) => (
                <td data-label={HEAD_NAME[h]} className="r num" key={h}>
                  {g.key === "credit" && !isZero(g.taxes[h]) ? `−${amountOrDash(g.taxes[h])}` : amountOrDash(g.taxes[h])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <th scope="row" className="rowname">
              For 4(A)(5) All other ITC
            </th>
            {TAX_HEADS.map((h) => (
              <td data-label={HEAD_NAME[h]} className="r num" key={h}>
                <b>{amountOrDash(g2b.total[h])}</b>
              </td>
            ))}
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

function PurchaseBills({ data, error, onCopy }: { data: PurchaseTax | undefined; error: ApiError | null; onCopy: (values: Record<string, string>) => void }) {
  if (error) return <Banner tone="error">{errorText(error)}</Banner>;
  if (!data) return <Loading />;
  const notes = data.notes ?? [];
  const counted = data.sections.reduce((n, s) => n + s.bills, 0) + notes.reduce((n, s) => n + (s.notes ?? 0), 0);
  const count = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
  const plural = (n: number) => count(n, "bill");
  const docs = (bills: number, nts = 0) => [bills ? count(bills, "bill") : "", nts ? count(nts, "note") : ""].filter(Boolean).join(", ");
  // Supplier credit notes (#551) can outweigh a month's bills. A box can't take a negative figure, so nothing is copied.
  const below = TAX_HEADS.some((h) => data.total[h].trim().startsWith("-"));
  // State/UT tax is never typed: the worksheet takes it from central tax, as the offline utility does.
  const copy = () => onCopy(Object.fromEntries(TAX_HEADS.filter((h) => h !== "sgst").map((h) => [data.copy_to[h], isZero(data.total[h]) ? "" : data.total[h]])));
  const g2b = data.gstr2b ?? null;
  const billsTotal = data.bills_total ?? data.total;
  const from2b = data.source === "gstr2b" && g2b !== null;
  return (
    <Panel
      title={from2b ? "From your GSTR-2B, checked against your purchase bills" : "From your purchase bills (by date received, or bill date)"}
      aside={
        <MembersOnly>
          <Button type="button" variant="secondary" className="btn-sm" disabled={counted === 0 || below} onClick={copy}>
            Copy into 4(A)(5)
          </Button>
        </MembersOnly>
      }
    >
      {from2b && <FromGstr2b g2b={g2b} />}
      {g2b && g2b.missing.length > 0 && (
        <Banner tone="info">
          Upload your GSTR-2B for {g2b.missing.map(monthName).join(", ")} to build 4(A)(5) from it. Until then the figure below is the total of your bills.
        </Banner>
      )}
      {from2b && <p className="pad hint">Your purchase bills, to check against the GSTR-2B:</p>}
      {/* Scrolls inside once there are many kinds of rows (bills, notes, kept out), so the tab keeps to one screen. */}
      <div className="tablewrap scrollpanel" tabIndex={0} role="region" aria-label="Purchase bills for 4(A)(5)">
        <table className="rowcards ltable">
          <thead>
            <tr>
              <th scope="col">Bills</th>
              {TAX_HEADS.map((h) => (
                <th scope="col" className="r" key={h}>
                  {HEAD_NAME[h]}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.sections.map((s) => (
              <tr key={s.key}>
                <th scope="row" className="rowname">
                  {SECTION_NAME[s.key] ?? s.key} <span className="sub2">{plural(s.bills)}</span>
                </th>
                {TAX_HEADS.map((h) => (
                  <td data-label={HEAD_NAME[h]} className="r num" key={h}>
                    {amountOrDash(s.taxes[h])}
                  </td>
                ))}
              </tr>
            ))}
            {notes.map((n) => (
              <tr key={n.key}>
                <th scope="row" className="rowname">
                  {NOTE_NAME[n.key] ?? n.key}{" "}
                  <span className="sub2">
                    {count(n.notes ?? 0, "note")}: {n.refs.join(", ")}
                  </span>
                </th>
                {TAX_HEADS.map((h) => (
                  <td data-label={HEAD_NAME[h]} className="r num" key={h}>
                    {isZero(n.taxes[h]) ? amountOrDash(n.taxes[h]) : `${n.key === "credit" ? "−" : "+"}${amountOrDash(n.taxes[h])}`}
                  </td>
                ))}
              </tr>
            ))}
            {data.excluded.map((x) => (
              <tr key={x.key}>
                <th scope="row" className="rowname">
                  Not in 4(A)(5): {REASON_SHORT[x.key] ?? x.key}{" "}
                  <span className="sub2">
                    {docs(x.bills, x.notes)}: {x.refs.join(", ")}
                  </span>
                </th>
                {TAX_HEADS.map((h) => (
                  <td data-label={HEAD_NAME[h]} className="r num" key={h}>
                    {amountOrDash(x.taxes[h])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <th scope="row" className="rowname">
                {from2b ? "Your bills' total (for checking)" : "For 4(A)(5) All other ITC"}
              </th>
              {TAX_HEADS.map((h) => (
                <td data-label={HEAD_NAME[h]} className="r num" key={h}>
                  <b>{amountOrDash(from2b ? billsTotal[h] : data.total[h])}</b>
                </td>
              ))}
            </tr>
          </tfoot>
        </table>
      </div>
      <div className="pad">
        {below && (
          <p className="hint">
            Credit notes from suppliers are more than this period's credit for at least one tax, so nothing is copied. The GST portal fills 4(A)(5) with the figure below zero (GSTR-3B FAQ Q6): leave it as the portal shows it.
          </p>
        )}
        <p className="hint">
          {from2b
            ? "Credit is claimed only for what is in your GSTR-2B (Section 16(2)(aa), Rule 36(4)), for goods you have received. More in the note below."
            : "Claim only what is in your GSTR-2B for this month, for goods you have received. Upload your GSTR-2B to build this from it. More in the note below."}
        </p>
        <details>
          <summary>Why some bills are not counted, and purchases that never get credit</summary>
          <p className="hint">{data.warning}</p>
          <p className="hint">{data.credit_note_note}</p>
          {data.excluded.map((x) => (
            <p className="hint" key={x.key}>
              {x.text}
            </p>
          ))}
          <p className="hint">{data.blocked_note}</p>
          <p className="hint">{data.depreciation_note}</p>
          <p className="hint">{data.exempt_note}</p>
        </details>
      </div>
    </Panel>
  );
}

function WorksheetForm({ businessId, instanceId, ws, tab, onTab }: { businessId: string; instanceId: string; ws: Worksheet; tab: number; onTab: (i: number) => void }) {
  const support = useSupportView() !== undefined;
  const save = useSaveEntries(businessId, instanceId);
  const purchaseTax = usePurchaseTax(businessId, instanceId);
  const [copied, setCopied] = useState(false);
  const [values, setValues] = useState<Record<string, string>>(() => typedOnly(ws.entries));
  const [saved, setSaved] = useState(false);
  // The save these boxes were last in step with. A second save from an old one is refused by the server, so a stale
  // form can never overwrite what someone else saved without the person choosing to see it first.
  const [baseSeq, setBaseSeq] = useState<number | null>(ws.entries_seq);
  const err: ApiError | null = save.error;
  const entry: Entry = {
    values,
    err,
    set: (name, v) => {
      setSaved(false);
      setValues((cur) => ({ ...cur, [name]: v }));
    },
  };
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const entries: Record<string, string> = {};
    for (const [k, v] of Object.entries(values)) if (v.trim() !== "") entries[k] = v;
    save.mutate(
      { entries, based_on_seq: baseSeq },
      {
        onSuccess: (r) => {
          setBaseSeq(r.entries_seq);
          setSaved(true);
        },
        // A refused box may be on another tab: open that tab, so the person sees the note under the box.
        onError: (e) => {
          const at = tabOfField((e as ApiError).field);
          if (at >= 0) onTab(at);
        },
      },
    );
  };
  const showSaved = () => {
    setValues(typedOnly(ws.entries));
    setBaseSeq(ws.entries_seq);
    setSaved(false);
    save.reset();
  };
  const stale = err?.code === "worksheet_changed";
  const o = ws.outward;
  const tabs: { key: string; label: ReactNode; panel: ReactNode }[] = [
    { key: "31", label: WORKSHEET_TAB_LABELS[0], panel: <Outward31 o={o} entry={entry} /> },
    { key: "32", label: WORKSHEET_TAB_LABELS[1], panel: <Inter32 o={o} /> },
    {
      key: "4p",
      label: WORKSHEET_TAB_LABELS[2],
      panel: (
        <PurchaseBills
          data={purchaseTax.data}
          error={purchaseTax.error}
          onCopy={(copy) => {
            setSaved(false);
            setValues((cur) => ({ ...cur, ...copy }));
            setCopied(true);
            onTab(WORKSHEET_TABS.indexOf("4a"));
          }}
        />
      ),
    },
    {
      key: "4a",
      label: WORKSHEET_TAB_LABELS[3],
      panel: (
        <Panel title="4(A) ITC available" aside={<span className="hint">From your GSTR-2B on the GST portal.</span>}>
          {copied && (
            <Banner>
              {purchaseTax.data?.source === "gstr2b"
                ? "4(A)(5) now shows the credit from your GSTR-2B. Check it, then save."
                : "4(A)(5) now shows the tax from your purchase bills. Check it against your GSTR-2B, then save."}
            </Banner>
          )}
          <EntryTable
            tables={[byId("t4a")]}
            entry={entry}
            cols={TAX_HEADS.slice()}
            first="Details"
            foot={
              Object.keys(ws.net_itc).length > 0 && (
                <tfoot>
                  <tr>
                    <th scope="row" className="rowname">
                      4(C) Net ITC, from what you saved <span className="sub2">Available minus reversed. For your reference only.</span>
                    </th>
                    {TAX_HEADS.map((h) => (
                      <td data-label={HEAD_NAME[h]} className="r num" key={h}>
                        {amountOrDash(ws.net_itc[h])}
                      </td>
                    ))}
                  </tr>
                </tfoot>
              )
            }
          />
        </Panel>
      ),
    },
    {
      key: "4bd",
      label: WORKSHEET_TAB_LABELS[4],
      panel: (
        <Panel title="4(B) ITC reversed and 4(D) other details">
          <EntryTable tables={[byId("t4b"), byId("t4d")]} entry={entry} cols={TAX_HEADS.slice()} first="Details" />
        </Panel>
      ),
    },
    {
      key: "5",
      label: WORKSHEET_TAB_LABELS[5],
      panel: (
        <div className="grid2">
          <Panel title="5 Exempt, nil-rated and non-GST inward supplies">
            <EntryTable tables={[byId("t5")]} entry={entry} cols={["inter", "intra"]} first="Nature of supplies" />
          </Panel>
          <Panel title="5.1 Interest" aside={<span className="hint">Type it if the portal shows any.</span>}>
            <EntryTable tables={[byId("t5_1")]} entry={entry} cols={TAX_HEADS.slice()} first="Details" />
            <p className="pad hint">We never work out interest or late fee.</p>
          </Panel>
        </div>
      ),
    },
  ];
  return (
    <form onSubmit={submit} noValidate aria-label="What you enter yourself">
      <Tabs label="GSTR-3B tables" tabs={tabs} current={tab} onChange={onTab} keepMounted />
      <div className="bar">
        <MembersOnly instead={<span className="hint">What the business typed. Only its own people can change it.</span>}>
          <Button type="submit" variant={ws.built ? "primary" : "secondary"} busy={save.isPending}>
            Save what I entered
          </Button>
        </MembersOnly>
        {saved && <Banner>Saved.</Banner>}
        {stale && (
          <Banner tone="error">
            Your changes were not saved. Someone else saved this worksheet while you were typing. Your boxes still show what you typed.{" "}
            <Button type="button" variant="secondary" className="btn-sm" onClick={showSaved}>
              Show what was saved instead
            </Button>
          </Banner>
        )}
        {err && !err.field && !stale && <Banner tone="error">{errorText(err)}</Banner>}
        {err?.field && (
          <Banner tone="error">
            Some amounts need a change{tabOfField(err.field) >= 0 ? ` in ${WORKSHEET_TAB_LABELS[tabOfField(err.field)]}` : ""}. {errorText(err)}
          </Banner>
        )}
        {!saved && !err && !support && <span className="hint">Saves the boxes on every tab. The boxes are typed by you: we keep them and show them back, and do not check them against the GST rules. Leave a box empty if it is nil.</span>}
      </div>
    </form>
  );
}

export const WORKSHEET_TABS = ["31", "32", "4p", "4a", "4bd", "5"];
const WORKSHEET_TAB_LABELS = ["3.1 Outward", "3.2 Inter-state", "4 From purchase bills", "4(A) Credit", "4(B), 4(D) Reversed", "5 Exempt and interest"];
/** The tab that holds a typed box, from the table id at the start of its field name (`t4a.<row>.cgst` is on 4(A)). -1 if none. */
const TABLE_TAB: Record<string, string> = { t3_1: "31", t4a: "4a", t4b: "4bd", t4d: "4bd", t5: "5", t5_1: "5" };
function tabOfField(field: string | null | undefined): number {
  const key = field ? TABLE_TAB[field.split(".")[0]] : undefined;
  return key ? WORKSHEET_TABS.indexOf(key) : -1;
}

/** /b/:id/filing/:instanceId/worksheet (R1-M8b W4; mocks v16 "GSTR-3B worksheet"): numbers to check and enter on the GST portal, in tabs. Never a filing. */
export function WorksheetPage() {
  const { businessId = "", instanceId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const allowed = business !== undefined && canViewReturns(business);
  const q = useWorksheet(businessId, instanceId, allowed);
  const build = useBuildWorksheet(businessId, instanceId);
  const { row } = useReturnRow(businessId, instanceId, allowed);
  const [tab, setTab] = useTab(WORKSHEET_TABS);

  if (businesses.isPending) {
    return (
      <main className="page" aria-busy="true">
        <Loading />
      </main>
    );
  }
  if (!business) return <NotFound />;
  if (!allowed || (q.isError && q.error.status === 404)) return <NoAccess businessId={businessId} />;
  const ws = q.data;

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page page-wide ledger">
        <LedgerHead
          trail={
            <>
              <Link to={`/b/${businessId}/filing`}>Your GST filing</Link> / GSTR-3B worksheet
              {ws && <span className="chip chip-warn">{ws.label}</span>}
            </>
          }
          title={row ? `GSTR-3B worksheet, ${row.period_label}` : "GSTR-3B worksheet"}
          lead={ws ? `${ws.note} ${ws.offset_note} Nothing here is sent to the portal.` : undefined}
          actions={
            <>
              {ws?.available && ws.built && !isSupport(business) && (
                <>
                  <Button variant="secondary" className="btn-sm" disabled={!ws.can_build} busy={build.isPending} onClick={() => build.mutate()} title="The Excel file and the PDF have what you have saved.">
                    Build again
                  </Button>
                  <ExcelButton businessId={businessId} instanceId={instanceId} />
                  <PdfButton key={`${ws.outward?.version ?? 0}-${ws.entries_seq ?? 0}`} businessId={businessId} instanceId={instanceId} />
                </>
              )}
              <Link className="btn btn-secondary btn-sm" to={`/b/${businessId}/filing/${instanceId}/portal-guide-3b`}>
                How to enter this on the GST portal
              </Link>
            </>
          }
        />
        {q.isPending && <Loading query={q} />}
        {q.isError && q.error.status !== 404 && <Banner tone="error">We couldn't load the worksheet. {errorText(q.error)}</Banner>}
        {ws && !ws.available && (
          <Panel title="Your worksheet">
            <p className="pad">Your worksheet is here, but its figures are not available on your plan yet.</p>
          </Panel>
        )}
        {ws?.available && (
          <>
            {ws.out_of_date && <Banner tone="error">Your GSTR-1 has changed since this worksheet was built. <MembersOnly>Build it again to see the new figures. What you entered is kept.</MembersOnly></Banner>}
            {ws.build_blocked_by && <Banner>{ws.build_blocked_by}</Banner>}
            {build.isError && <Banner tone="error">{errorText(build.error)}</Banner>}
            {!ws.built && (
              <div className="toolbar">
                <MembersOnly>
                  <Button disabled={!ws.can_build} busy={build.isPending} onClick={() => build.mutate()}>
                    Build the worksheet
                  </Button>
                </MembersOnly>
                <span className="hint">The outward supplies have not been built yet.</span>
              </div>
            )}
            <WorksheetForm businessId={businessId} instanceId={instanceId} ws={ws} tab={tab} onTab={setTab} />
          </>
        )}
      </main>
    </>
  );
}
