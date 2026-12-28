import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { errorText } from "../../api/errors";
import type { components } from "../../api/schema";
import { canPrepareReturns, canViewReturns, isSupport } from "../../auth/roles";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { formatDate } from "../../format/dates";
import { formatRate } from "../../format/money";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { Field } from "../../kit/Field";
import { NotFound } from "../../kit/NotFound";
import { NoAccess } from "../../kit/NoAccess";
import { Loading } from "../../kit/Loading";
import { Pager } from "../../kit/Pager";
import { Tabs } from "../../kit/Tabs";
import { useSupportView } from "../../kit/SupportView";
import { TopBar } from "../../kit/TopBar";
import { ExportPanel, type ExportJob } from "./ExportPanel";
import { useAccept, useExportStatus } from "./export";
import { FiledPanel } from "./FiledPanel";
import { Code, LedgerHead, Panel, amountOrDash, useTab } from "./ledger";
import { Table13Panel } from "./Table13Panel";
import { useTable13 } from "./table13";
import { returnKey, useReturnDetail, useSectionRows, type ReturnDetail, type SectionName } from "./returns";
import { TEXT_MAX } from "../../kit/limits";

type Group = components["schemas"]["FindingGroupOut"];
type Finding = components["schemas"]["FindingOut"];

const FORM: Record<string, string> = { GSTR1: "GSTR-1", IFF: "Invoice furnishing facility (IFF)" };

/** What a business owner reads for each check the server runs. The code stays as a small tag, never the only label. */
const CHECKS: Record<string, string> = {
  "C-01": "HSN code missing",
  "C-02": "Customer GSTIN not valid",
  "C-03": "Invoice number too long or has characters the portal rejects",
  "C-04": "Same invoice number used more than once",
  "C-05": "Place of supply is not a known state",
  "C-07": "Business sales have no HSN summary",
  "C-08": "Documents issued (Table 13) not confirmed",
  "C-09": "The sections and the HSN summary do not add up",
  "C-10": "HSN code has too few digits",
  "C-11": "Business sales in this IFF are over its limit",
  "C-12": "Net sales to consumers in one state came out negative",
  "C-13": "More rows than one portal file holds",
  "C-16": "Rules still marked provisional",
  "C-17": "The offline tool may work the tax out differently",
  "C-18": "Unit code (UQC) the portal does not know",
  "C-19": "IFF not marked filed: its invoices are in this quarter",
  "C-20": "IFF submitted but not filed: file it first",
  "C-21": "Marketplace sales have no e-commerce operator GSTIN",
  "C-22": "A rate that is not a GST rate on the date",
  "C-23": "0% sales are reported as nil-rated",
  "C-24": "A marketplace report is missing",
  "C-25": "The marketplace's own summary says something else",
  "A-01": "Tax does not equal taxable value times rate",
  "A-02": "Tax heads do not fit the place of supply",
  "A-03": "CGST and SGST are not equal",
  "A-04": "Invoice number also used in another financial year",
};
/** Blocks that are not fixed in the uploads or invoices (#527). */
const BLOCK_NOTE: Record<string, string> = {
  "C-07": "This is on our side, not in your data. Don't use this return; we have been told.",
  "C-08": "Check the rows on the Documents issued tab and confirm them. It can't be accepted.",
  "C-09": "This is on our side, not in your data. Don't use this return; we have been told.",
};
export const CHECK_CODES = () => Object.keys(CHECKS);

const LEVEL: Record<string, { label: string; chip: string; order: number }> = {
  block: { label: "Look at this first", chip: "chip chip-bad", order: 0 },
  warn: { label: "Please check", chip: "chip chip-warn", order: 1 },
  info: { label: "For your information", chip: "chip chip-info", order: 2 },
};

const SECTIONS: { name: SectionName; title: string; code: string; table: string; hint: string }[] = [
  { name: "b2b", title: "Sales to businesses", code: "B2B", table: "Table 4A", hint: "One row per invoice and tax rate." },
  { name: "b2cl", title: "Large inter-state sales to consumers", code: "B2CL", table: "Table 5", hint: "One row per invoice and tax rate." },
  { name: "b2cs", title: "Other sales to consumers", code: "B2CS", table: "Table 7", hint: "One row per state and tax rate." },
  { name: "cdnr", title: "Credit and debit notes to businesses", code: "CDNR", table: "Table 9B", hint: "One row per note and tax rate." },
  { name: "cdnur", title: "Credit and debit notes to consumers", code: "CDNUR", table: "Table 9B", hint: "Notes against large inter-state consumer sales." },
  { name: "nil", title: "Nil-rated sales (0%)", code: "NIL", table: "Table 8", hint: "One row per kind of supply: inter- or intra-state, to a business or a consumer." },
  { name: "eco", title: "Sales through e-commerce operators", code: "ECO", table: "Table 14", hint: "Liable to collect tax u/s 52 (TCS): one row per operator GSTIN, net of returns. These sales are also in the tables above." },
  { name: "hsn_b2b", title: "HSN summary: business sales", code: "HSN", table: "Table 12", hint: "One row per HSN, unit and rate." },
  { name: "hsn_b2c", title: "HSN summary: consumer sales", code: "HSN", table: "Table 12", hint: "One row per HSN, unit and rate." },
];

type Kind = "text" | "date" | "money" | "rate" | "note" | "supply";
type Col = { label: string; key: string; kind: Kind };
const col = (label: string, key: string, kind: Kind = "text"): Col => ({ label, key, kind });
const TAX = [col("Taxable value", "taxable_value", "money"), col("IGST", "igst", "money"), col("CGST", "cgst", "money"), col("SGST", "sgst", "money"), col("Cess", "cess", "money")];
const COLUMNS: Record<SectionName, Col[]> = {
  b2b: [col("Invoice", "invoice_number"), col("Date", "invoice_date", "date"), col("Customer", "recipient_name"), col("GSTIN", "recipient_gstin"), col("Invoice value", "invoice_value", "money"), col("State code", "pos_state_code"), col("Rate", "rate", "rate"), ...TAX],
  b2cl: [col("Invoice", "invoice_number"), col("Date", "invoice_date", "date"), col("Invoice value", "invoice_value", "money"), col("State code", "pos_state_code"), col("Rate", "rate", "rate"), ...TAX],
  b2cs: [col("State code", "pos_state_code"), col("Rate", "rate", "rate"), ...TAX],
  cdnr: [col("Note", "note_number"), col("Type", "note_type", "note"), col("Date", "note_date", "date"), col("Customer", "recipient_name"), col("GSTIN", "recipient_gstin"), col("Note value", "note_value", "money"), col("Against invoice", "original_doc_number"), col("Rate", "rate", "rate"), ...TAX],
  cdnur: [col("Note", "note_number"), col("Type", "note_type", "note"), col("Date", "note_date", "date"), col("Note value", "note_value", "money"), col("Against invoice", "original_doc_number"), col("Rate", "rate", "rate"), ...TAX],
  hsn_b2b: [col("HSN", "hsn"), col("Unit", "uqc"), col("Rate", "rate", "rate"), col("Quantity", "quantity"), ...TAX],
  hsn_b2c: [col("HSN", "hsn"), col("Unit", "uqc"), col("Rate", "rate", "rate"), col("Quantity", "quantity"), ...TAX],
  nil: [col("Kind of supply", "supply_type", "supply"), col("Nil-rated value", "taxable_value", "money")],
  eco: [col("Operator GSTIN", "operator_gstin"), col("Net value", "taxable_value", "money"), col("IGST", "igst", "money"), col("CGST", "cgst", "money"), col("SGST", "sgst", "money"), col("Cess", "cess", "money")],
};
/** GSTR-1 Table 8's four kinds of supply (#860). */
const SUPPLY: Record<string, string> = {
  INTRB2B: "Inter-state, to registered buyers",
  INTRAB2B: "Intra-state, to registered buyers",
  INTRB2C: "Inter-state, to unregistered buyers",
  INTRAB2C: "Intra-state, to unregistered buyers",
};

function show(value: unknown, kind: Kind): string {
  if (value === null || value === undefined || value === "") return "—";
  const s = String(value);
  if (kind === "note") return s === "D" ? "Debit (adds)" : s === "C" ? "Credit (takes off)" : s; // GSTR-1 note type (#484)
  if (kind === "supply") return SUPPLY[s] ?? s;
  return kind === "money" ? amountOrDash(s) : kind === "rate" ? formatRate(s) : kind === "date" ? formatDate(s) : s;
}

const HEADS = [
  ["Taxable value", "taxable_value"],
  ["IGST", "igst"],
  ["CGST", "cgst"],
  ["SGST", "sgst"],
  ["Cess", "cess"],
] as const;
const isNil = (v: string) => amountOrDash(v) === "—";

/** Totals (mocks v16): the tax in the return, and whether the HSN summary agrees with it. */
function TotalsPanel({ totals, banner }: { totals: ReturnDetail["totals"]; banner: string | null }) {
  const gaps = HEADS.filter(([, k]) => !isNil(totals.gap[k]));
  return (
    <Panel title="Totals" aside={gaps.length === 0 ? <span className="chip chip-ok">Matches</span> : <span className="chip chip-warn">Differs</span>}>
      {HEADS.map(([label, k]) => (
        <div className="kv" key={k}>
          <span>{label === "Taxable value" ? "Taxable value in this return" : `${label} in this return`}</span>
          <span className="num">{amountOrDash(totals.liability[k])}</span>
        </div>
      ))}
      <div className="kv total">
        <span>Difference from the HSN summary</span>
        <span className="num">{gaps.length === 0 ? "—" : gaps.map(([label, k]) => `${label} ${amountOrDash(totals.gap[k])}`).join(" · ")}</span>
      </div>
      <p className="pad hint">The difference should be nil when every sale has an HSN code. {banner}</p>
    </Panel>
  );
}

function FindingGroup({ group, findings, businessId, instanceId, canAccept }: { group: Group; findings: Finding[]; businessId: string; instanceId: string; canAccept: boolean }) {
  const level = LEVEL[group.level] ?? LEVEL.info;
  const support = useSupportView() !== undefined; // the links below are for whoever can change the settings
  const mine = findings.filter((f) => f.code === group.code && f.level === group.level); // a check has a group per level (#885)
  const accept = useAccept(businessId, instanceId);
  const [note, setNote] = useState("");
  const waiting = group.level === "warn" ? group.count - group.accepted : 0;
  const done = group.level === "warn" && waiting === 0;
  return (
    <details className={`issue ${group.level === "block" ? "bad" : done ? "ok" : ""}`.trim()}>
      <summary>
        <span className="ic" aria-hidden="true">
          {done ? "✓" : group.level === "info" ? "i" : "!"}
        </span>
        <span className="tx">
          <b>
            {CHECKS[group.code] ?? "Check"} <Code>{group.code}</Code>
          </b>
          <span className="chips">
            <span className={level.chip}>{level.label}</span> <span className="chip">{group.count === 1 ? "1 item" : `${group.count} items`}</span>
            {done && <span className="chip chip-ok">Accepted</span>}
          </span>
        </span>
        <span className="more">Details</span>
      </summary>
      <div className="issue-body">
        <ul>
          {mine.map((f) => (
            <li key={f.subject_fp}>
              {f.message}
              {f.source_refs.length > 0 && <span className="hint"> From {f.source_refs.join(", ")}.</span>}
              {f.level === "warn" && f.accepted && <span className="chip chip-ok">Accepted</span>}
            </li>
          ))}
        </ul>
        {!support && group.code === "C-21" && (
          <p className="hint">
            <Link to={`/b/${businessId}/onboarding/marketplaces`}>Enter Flipkart's GSTIN for your state</Link>, then this check clears by itself.
          </p>
        )}
        {!support && group.code === "C-18" && mine.some((f) => f.message.includes("Marketplaces you sell on")) && (
          <p className="hint">
            <Link to={`/b/${businessId}/onboarding/marketplaces`}>Choose the unit for marketplace sales</Link>, then this check clears by itself.
          </p>
        )}
        {group.level === "block" && group.code !== "C-21" && <p className="hint">{BLOCK_NOTE[group.code] ?? "This has to be fixed in your uploads or invoices. It can't be accepted."}</p>}
        {canAccept && waiting > 0 && (
          <form
            noValidate
            onSubmit={(e) => {
              e.preventDefault();
              accept.mutate({ check_code: group.code, note: note.trim() });
            }}
          >
            <Field maxLength={TEXT_MAX.reason} label="Why is this fine to file as it is?" value={note} onChange={(e) => setNote(e.target.value)} hint="Your reason is kept with the return. If these rows change later you will be asked again." />
            {accept.isError && <Banner tone="error">{errorText(accept.error)}</Banner>}
            <Button type="submit" variant="secondary" className="btn-sm" busy={accept.isPending} disabled={!note.trim()}>
              Accept as shown
            </Button>
          </form>
        )}
      </div>
    </details>
  );
}

const CHECKS_PAGE = 4;

function ChecksPanel({ d, businessId, instanceId, canAccept, left }: { d: ReturnDetail; businessId: string; instanceId: string; canAccept: boolean; left: number }) {
  const [page, setPage] = useState(0);
  const groups = [...d.finding_groups].sort((a, b) => (LEVEL[a.level]?.order ?? 9) - (LEVEL[b.level]?.order ?? 9) || a.code.localeCompare(b.code));
  const at = Math.min(page, Math.max(0, Math.ceil(groups.length / CHECKS_PAGE) - 1));
  const shown = groups.slice(at * CHECKS_PAGE, at * CHECKS_PAGE + CHECKS_PAGE);
  return (
    <Panel title="Checks" aside={left > 0 ? <span className="chip chip-warn">{left} to fix</span> : <span className="chip chip-ok">All fixed</span>}>
      {groups.length === 0 ? (
        <div className="issue ok">
          <span className="ic" aria-hidden="true">
            ✓
          </span>
          <div className="tx">
            <b>The checks found nothing to look at.</b>
          </div>
        </div>
      ) : (
        <>
          {shown.map((g) => (
            <FindingGroup key={`${g.code}-${g.level}`} group={g} findings={d.findings} businessId={businessId} instanceId={instanceId} canAccept={canAccept} />
          ))}
          {groups.length > CHECKS_PAGE && <Pager page={at} size={CHECKS_PAGE} shown={shown.length} total={groups.length} noun="checks" onPage={setPage} />}
        </>
      )}
    </Panel>
  );
}

const ROWS_PAGE = 8;

/** One section's rows, eight to a page. The server sends 100 at a time; the next lot is asked for when a page needs it. */
function SectionRows({ businessId, instanceId, name, count, fingerprint, onBack }: { businessId: string; instanceId: string; name: SectionName; count: number; fingerprint: string; onBack: () => void }) {
  const info = SECTIONS.find((s) => s.name === name)!;
  const [page, setPage] = useState(0);
  const rows = useSectionRows(businessId, instanceId, name, count > 0);
  const queryClient = useQueryClient();
  const pages = rows.data?.pages ?? [];
  const changed = pages.some((p) => p.fingerprint !== fingerprint);
  // The columns are table-driven per section, so the typed rows are read by key here.
  const all = pages.flatMap((p) => p.rows as unknown as Record<string, unknown>[]);
  const shown = all.slice(page * ROWS_PAGE, page * ROWS_PAGE + ROWS_PAGE);
  const needMore = (page + 1) * ROWS_PAGE > all.length && rows.hasNextPage && !rows.isFetchingNextPage && !changed;
  useEffect(() => {
    if (needMore) void rows.fetchNextPage();
  }, [needMore, rows]);
  const cols = COLUMNS[name];
  // #507: rows from an IFF month that can still be filed carry "will be included unless you file the IFF ... by ...".
  const provisional = new Map(pages.flatMap((p) => p.provisional ?? []).flatMap((x) => x.documents.map((n) => [n, x.message] as const)));
  const note = (r: Record<string, unknown>) => provisional.get(String(r.invoice_number ?? r.note_number ?? ""));
  return (
    <Panel
      title={
        <>
          {info.title}
          <Code>{info.code}</Code>{" "}
          <span className="sub2">
            {info.table}. {info.hint} Where each row came from is in the last column.
          </span>
        </>
      }
      aside={
        <Button variant="secondary" className="btn-sm" onClick={onBack}>
          All sections
        </Button>
      }
    >
      {rows.isError && <Banner tone="error">We couldn't load these rows. {errorText(rows.error)}</Banner>}
      {changed ? (
        <Banner tone="error">
          This return changed while you were reading it, so these rows are not shown.{" "}
          <Button onClick={() => void queryClient.resetQueries({ queryKey: returnKey(businessId, instanceId) })}>Reload the return</Button>
        </Banner>
      ) : (
        <>
          {rows.isPending && count > 0 && <Loading rows={2} />}
          {shown.length > 0 && (
            // Wide sections scroll sideways, so the box takes keyboard focus to scroll with the arrow keys (axe
            // scrollable-region-focusable, #486).
            <div className="tablewrap" tabIndex={0} role="region" aria-label={`Rows of ${info.title}`}>
              <table className="rowcards lt dense">
                <thead>
                  <tr>
                    {cols.map((c) => (
                      <th scope="col" key={c.key} className={c.kind === "money" ? "r" : undefined}>
                        {c.label}
                      </th>
                    ))}
                    <th scope="col">Where it came from</th>
                  </tr>
                </thead>
                <tbody>
                  {shown.map((r, j) => (
                    <tr key={page * ROWS_PAGE + j}>
                      {cols.map((c) => (
                        <td data-label={c.label} key={c.key} className={c.kind === "money" ? "r num" : c.kind === "date" ? "num" : undefined}>
                          {show(r[c.key], c.kind)}
                        </td>
                      ))}
                      <td data-label="Where it came from" className="sub2">
                        {(r.source_refs as string[]).join(", ")}
                        {note(r) && <div className="chip chip-warn">{note(r)}</div>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {rows.isFetchingNextPage && <Loading rows={2} />}
          <Pager page={page} size={ROWS_PAGE} shown={shown.length} total={count} noun="rows" onPage={setPage} />
        </>
      )}
    </Panel>
  );
}

function Contents({ d, businessId, instanceId }: { d: ReturnDetail; businessId: string; instanceId: string }) {
  const [open, setOpen] = useState<SectionName | null>(null);
  if (open) {
    const info = d.sections.find((x) => x.name === open);
    return <SectionRows businessId={businessId} instanceId={instanceId} name={open} count={info?.rows_count ?? 0} fingerprint={d.fingerprint} onBack={() => setOpen(null)} />;
  }
  return (
    <>
      {(d.provisional ?? []).map((p) => (
        <Banner key={p.period_label} tone="warn">
          {p.message} That covers {p.documents.length === 1 ? "1 document" : `${p.documents.length} documents`}: {p.documents.join(", ")}.
        </Banner>
      ))}
      <Panel
      title="What is in the return"
      aside={
        <span className="hint">
          {d.line_items === 1 ? "1 line" : `${d.line_items} lines`} from {d.members_count === 1 ? "1 invoice or note" : `${d.members_count} invoices and notes`}. Nothing here changes your invoices.
        </span>
      }
    >
      <div className="tablewrap" tabIndex={0} role="region" aria-label="Sections of the return">
        <table className="rowcards lt dense">
          <thead>
            <tr>
              <th scope="col">Section</th>
              <th scope="col" className="r">
                Rows
              </th>
              <th scope="col" className="r">
                Taxable value
              </th>
              <th scope="col" className="r">
                IGST
              </th>
              <th scope="col" className="r">
                CGST
              </th>
              <th scope="col" className="r">
                SGST
              </th>
              <th scope="col" className="r">
                <span className="visually-hidden">Rows</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {SECTIONS.map((s) => {
              const info = d.sections.find((x) => x.name === s.name);
              const n = info?.rows_count ?? 0;
              return (
                <tr key={s.name}>
                  <td data-label="Section">
                    {s.title}
                    <Code>{s.code}</Code> <span className="sub2">{s.table}</span>
                  </td>
                  <td data-label="Rows" className="r num">{n > 0 ? n.toLocaleString("en-IN") : "—"}</td>
                  <td data-label="Taxable value" className="r num">{amountOrDash(info?.totals.taxable_value)}</td>
                  <td data-label="IGST" className="r num">{amountOrDash(info?.totals.igst)}</td>
                  <td data-label="CGST" className="r num">{amountOrDash(info?.totals.cgst)}</td>
                  <td data-label="SGST" className="r num">{amountOrDash(info?.totals.sgst)}</td>
                  <td className="r">
                    {n > 0 && (
                      <Button variant="link" onClick={() => setOpen(s.name)} aria-label={`See the rows of ${s.title} (${s.code})`}>
                        See rows
                      </Button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      </Panel>
    </>
  );
}

const TAB_KEYS = ["checks", "contents", "documents", "file"];

/**
 * /b/:id/filing/:instanceId (R1-M7, R1-M8; mocks v16 "GSTR-1 return"). The return the server builds from the
 * confirmed uploads and invoices, in four tabs so it fits one laptop screen: Checks and totals, What is in the return,
 * Documents issued (Table 13) and File and lock. The five steps above the tabs say where the person is and open the
 * tab for each. Nothing here changes how the return is worked out, the file, or the locking rules.
 */
export function ReturnPage() {
  const { businessId = "", instanceId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const detail = useReturnDetail(businessId, instanceId, !business || canViewReturns(business));
  const d = detail.data;
  const role = business?.role ?? "";
  const filed = d?.instance.status === "filed_locked";
  // Who sees Documents issued: whoever prepares the return, and support, who only reads it.
  const listed = Boolean(d && d.instance.form === "GSTR1" && !filed && business && canViewReturns(business));
  const t13 = useTable13(businessId, instanceId, listed);
  const [job, setJob] = useState<ExportJob>(null);
  const made = useExportStatus(businessId, instanceId, job?.id ?? null);
  useEffect(() => {
    if (job && d && job.madeFor !== d.fingerprint) setJob(null); // the return moved on: the old file is not this return's
  }, [d, job]);

  const groups = d?.finding_groups ?? [];
  const left = groups.reduce((n, g) => n + (g.level === "block" ? g.count : g.level === "warn" ? g.count - (g.accepted ?? 0) : 0), 0);
  const docsShown = listed && t13.isSuccess && t13.data.applies;
  const docsDone = !listed || (t13.isSuccess && (!t13.data.applies || (t13.data.confirmed && !t13.data.stale)));
  const fileMade = filed || made.data?.status === "ready";
  // Without ?tab, the page opens where the work is, chosen once when the return (and Table 13) have loaded, so a tab
  // never changes under the person while they work.
  const settled = Boolean(d) && (!listed || !t13.isPending);
  const [opening, setOpening] = useState<number | null>(null);
  useEffect(() => {
    if (opening === null && settled) setOpening(filed ? 3 : left > 0 ? 0 : !docsDone && docsShown ? 2 : 3);
  }, [opening, settled, filed, left, docsDone, docsShown]);
  const [tab, setTab] = useTab(TAB_KEYS, opening ?? 0);

  if (businesses.isPending) {
    return (
      <main className="page" aria-busy="true">
        <Loading />
      </main>
    );
  }
  if (!business) return <NotFound />;
  if (!canViewReturns(business) || (detail.isError && detail.error.status === 404)) return <NoAccess businessId={businessId} />;
  const form = d ? (FORM[d.instance.form] ?? d.instance.form) : "";
  const lead = !d
    ? undefined
    : isSupport(business)
      ? left > 0
        ? `${left === 1 ? "1 thing" : `${left} things`} still to fix before the file can be made.`
        : undefined
    : filed
      ? "Filed on the portal and locked here."
      : left > 0
        ? `Fix ${left === 1 ? "1 thing" : `${left} things`}${docsShown && !docsDone ? ", confirm documents issued," : ""} then make the file.`
        : docsShown && !docsDone
          ? "Confirm documents issued, then make the file."
          : !fileMade
            ? "Make the file for the GST portal."
            : "Upload the file on the portal, then mark it filed.";
  const steps: { title: string; text: string; done: boolean; tab: number }[] = d
    ? [
        { title: "Sales gathered", text: d.members_count === 1 ? "1 invoice or note" : `${d.members_count} invoices and notes`, done: true, tab: 1 },
        { title: "Fix the checks", text: left > 0 ? `${left} to fix` : "Done", done: left === 0, tab: 0 },
        { title: "Documents issued", text: "Table 13", done: docsDone, tab: docsShown ? 2 : 3 },
        { title: "Make the file", text: "JSON for the portal", done: fileMade, tab: 3 },
        { title: "Mark as filed", text: "After the portal", done: filed, tab: 3 },
      ]
    : [];
  const cur = steps.findIndex((s) => !s.done);
  const tabIndex = (key: string) => TAB_KEYS.indexOf(key);
  const tabs = d
    ? [
        {
          key: "checks",
          label: (
            <>
              Checks and totals <span className={`chip ${left > 0 ? "chip-warn" : "chip-ok"}`}>{left > 0 ? `${left} to fix` : "All fixed"}</span>
            </>
          ),
          panel: (
            <>
              {d.debit_notes.notice && <Banner tone="error">{d.debit_notes.notice}</Banner>}
              {d.ca_flags.length > 0 && (
                <Banner tone="warn">
                  <details className="caflags">
                    <summary>
                      <b>Not in this return yet.</b> {d.ca_flags.length === 1 ? "1 thing" : `${d.ca_flags.length} things`} Kartaa does not build yet: enter {d.ca_flags.length === 1 ? "it" : "them"} on the GST portal yourself. <span className="more">Show what</span>
                    </summary>
                    <ul>
                      {d.ca_flags.map((f) => (
                        <li key={f.code}>{f.text}</li>
                      ))}
                    </ul>
                  </details>
                </Banner>
              )}
              <div className="grid2 checks-grid">
                <ChecksPanel d={d} businessId={businessId} instanceId={instanceId} canAccept={canPrepareReturns(role) && !filed} left={left} />
                <TotalsPanel totals={d.totals} banner={d.banner} />
              </div>
            </>
          ),
        },
        { key: "contents", label: "What is in the return", panel: <Contents d={d} businessId={businessId} instanceId={instanceId} /> },
        ...(docsShown
          ? [
              {
                key: "documents",
                label: (
                  <>
                    Documents issued <span className={`chip ${docsDone ? "chip-ok" : "chip-warn"}`}>{docsDone ? "Confirmed" : "To confirm"}</span>
                  </>
                ),
                panel: <Table13Panel businessId={businessId} instanceId={instanceId} t={t13} />,
              },
            ]
          : []),
        {
          key: "file",
          label: (
            <>
              File and lock {filed ? <span className="chip chip-ok">Filed</span> : fileMade ? <span className="chip chip-info">File made</span> : null}
            </>
          ),
          panel: (
            <div className="grid2">
              {d.export && !filed ? (
                <ExportPanel businessId={businessId} instanceId={instanceId} gate={d.export} fingerprint={d.fingerprint} job={job} onJob={setJob} guideHref={`/b/${businessId}/filing/${instanceId}/portal-guide`} formLabel={d.instance.form === "IFF" ? "IFF" : "GSTR-1"} />
              ) : (
                <section className="dl" aria-labelledby="file">
                  <h2 id="file">Your {form} file</h2>
                  <p>{filed ? "This return is filed and locked. The file kept when you filed is beside this." : "There is no file to make for this return."}</p>
                </section>
              )}
              <FiledPanel businessId={businessId} instance={d.instance} role={role} offerSubmitted />
            </div>
          ),
        },
      ]
    : [];
  // A tab that is not offered (Documents issued after filing) opens the file tab instead.
  const visible = tabs.map((t) => t.key);
  const wanted = TAB_KEYS[tab];
  const at = visible.includes(wanted) ? visible.indexOf(wanted) : visible.length - 1;

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page page-wide ledger">
        {detail.isPending && <Loading query={detail} />}
        {detail.isError && <Banner tone="error">We couldn't load this return. {errorText(detail.error)}</Banner>}
        {d && (
          <>
            <LedgerHead
              trail={
                <>
                  <Link to={`/b/${businessId}/filing`}>Your GST filing</Link> / {form}
                  {d.instance.due_date && !filed && <span className="chip chip-info">Due {formatDate(d.instance.due_date)}</span>}
                  {filed && <span className="chip chip-ok">Filed and locked</span>}
                </>
              }
              title={`${form}, ${d.instance.period_label}`}
              lead={lead}
            />
            <ol className="flow" aria-label="Steps for this return">
              {steps.map((s, i) => (
                <li key={s.title} className={s.done ? "done" : i === cur ? "cur" : undefined}>
                  <button type="button" onClick={() => setTab(s.tab)} aria-current={i === cur ? "step" : undefined}>
                    <span className="n">{i + 1}</span>
                    <b>{s.title}</b>
                    <span className="t">{s.done && i > 0 ? "✓ Done" : s.text}</span>
                  </button>
                </li>
              ))}
            </ol>
            {settled && <Tabs label={`${form} ${d.instance.period_label}`} tabs={tabs} current={at} onChange={(i) => setTab(tabIndex(visible[i]))} keepMounted />}
          </>
        )}
      </main>
    </>
  );
}
