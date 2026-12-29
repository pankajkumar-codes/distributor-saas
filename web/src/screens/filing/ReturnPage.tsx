import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";

import { errorText } from "../../api/errors";
import type { components } from "../../api/schema";
import { canEditSettings, canPrepareReturns, canViewReturns, isSupport } from "../../auth/roles";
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
import { useAccept, useChanges, useExportStatus } from "./export";
import { FiledPanel } from "./FiledPanel";
import { OperatorFix, UnitFix } from "./FixHere";
import { Code, LedgerHead, Panel, amountOrDash, useTab } from "./ledger";
import { Table13Panel } from "./Table13Panel";
import { useTable13 } from "./table13";
import { returnKey, useReturnDetail, useSectionRows, type ReturnDetail, type SectionName } from "./returns";
import { TABLE13_CHECK, things, thingsToFix } from "./toDo";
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
  "C-17": "Tax differs from what the GST offline tool works out",
  "C-18": "Unit missing or not on the GST list",
  "C-19": "IFF not marked filed: its invoices are in this quarter",
  "C-20": "IFF submitted but not filed: file it first",
  "C-21": "The marketplace's GSTIN is missing",
  "C-22": "A rate that is not a GST rate on the date",
  "C-23": "0% sales are reported as nil-rated",
  "C-24": "A marketplace report is missing",
  "C-25": "The marketplace's own summary says something else",
  "A-01": "Tax does not equal taxable value times rate",
  "A-02": "Tax heads do not fit the place of supply",
  "A-03": "CGST and SGST are not equal",
  "A-04": "Invoice number also used in another financial year",
};
/** Checks that only found rounding when they are for information: all of them are one line on the page (#944, #958). */
const ROUNDING = ["A-01", "C-17"];
const isRounding = (x: { code: string; level: string }) => x.level === "info" && ROUNDING.includes(x.code);
/** Reasons to pick instead of typing. Nothing is chosen for the seller. */
const READY_REASON: Record<string, string> = {
  "A-01": "This is the tax printed on the invoice.",
  "C-17": "I am filing the tax on my invoices.",
  "C-24": "There was no such report for this month.",
};
/** Blocks that are not fixed in the uploads or invoices (#527). */
const BLOCK_NOTE: Record<string, string> = {
  "C-07": "This is on our side, not in your data. Don't use this return; we have been told.",
  "C-08": "Check the rows on the Documents issued step and confirm them. It can't be accepted.",
  "C-09": "This is on our side, not in your data. Don't use this return; we have been told.",
};
export const CHECK_CODES = () => Object.keys(CHECKS);

const LEVEL: Record<string, { label: string; chip: string; order: number }> = {
  block: { label: "Fix this", chip: "chip chip-bad", order: 0 },
  warn: { label: "Check and accept", chip: "chip chip-warn", order: 1 },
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

/** One check: what is wrong, how to fix it here, and the invoices or rows it is about. */
function FindingGroup({ group, findings, businessId, instanceId, canAccept, canFix, fill, first }: { group: Group; findings: Finding[]; businessId: string; instanceId: string; canAccept: boolean; canFix: boolean; fill: ReturnDetail["to_fill"]; first: boolean }) {
  const level = LEVEL[group.level] ?? LEVEL.info;
  const support = useSupportView() !== undefined; // the forms below are for whoever can change the settings
  const mine = findings.filter((f) => f.code === group.code && f.level === group.level); // a check has a group per level (#885)
  const accept = useAccept(businessId, instanceId);
  const [note, setNote] = useState("");
  // A report that is uploaded but not added does exist, so "no such report" is not offered for it.
  const ready = mine.some((f) => f.code === "C-24" && f.message.includes("not added")) ? undefined : READY_REASON[group.code];
  const waiting = group.level === "warn" ? group.count - (group.accepted ?? 0) : 0;
  const done = group.level === "warn" && waiting === 0;
  const units = group.code === "C-18" ? fill.units : [];
  const operators = group.code === "C-21" ? fill.operator_gstins : [];
  const here = units.length + operators.length > 0; // it can be fixed on this page
  const items = (
    // A long list scrolls in its own box, so the box takes keyboard focus (axe scrollable-region-focusable).
    <ul tabIndex={0} aria-label="What this check found">
      {mine.map((f) => (
        <li key={f.subject_fp}>
          {f.message}
          {f.source_refs.some((r) => !f.message.includes(r)) && <span className="hint"> From {f.source_refs.join(", ")}.</span>}
          {f.level === "warn" && f.accepted && <span className="chip chip-ok">Accepted</span>}
        </li>
      ))}
    </ul>
  );
  return (
    <details className={`issue ${group.level === "block" ? "bad" : done ? "ok" : ""}`.trim()} open={first}>
      <summary>
        <span className="ic" aria-hidden="true">
          {done ? "✓" : group.level === "info" ? "i" : "!"}
        </span>
        <span className="tx">
          <b>
            {CHECKS[group.code] ?? "Check"} <Code>{group.code}</Code>
          </b>
          <span className="chips">
            <span className={done ? "chip chip-ok" : level.chip}>{done ? "Accepted" : level.label}</span> <span className="sub2">{group.count === 1 ? "1 item" : `${group.count} items`}</span>
          </span>
        </span>
        <span className="more">Details</span>
      </summary>
      <div className="issue-body">
        {here && !support && (
          canFix ? (
            <>
              {units.length > 0 && <UnitFix businessId={businessId} sources={units} hint={fill.unit_hint} />}
              {operators.map((m) => (
                <OperatorFix key={m} businessId={businessId} market={m} />
              ))}
            </>
          ) : (
            <p>The owner or an admin can fill this in, here or in Settings, Marketplaces you sell on.</p>
          )
        )}
        {here ? (
          <details className="affected">
            <summary>{group.count === 1 ? "See the item" : `See the ${group.count} items`}</summary>
            {items}
          </details>
        ) : (
          items
        )}
        {group.level === "block" && !here && <p className="hint">{BLOCK_NOTE[group.code] ?? "This has to be fixed in your uploads or invoices. It can't be accepted."}</p>}
        {canAccept && waiting > 0 && (
          <form
            noValidate
            onSubmit={(e) => {
              e.preventDefault();
              accept.mutate({ check_code: group.code, note: note.trim() });
            }}
          >
            <Field maxLength={TEXT_MAX.reason} label="Why is this fine to file as it is?" value={note} onChange={(e) => setNote(e.target.value)} hint="Your reason is kept with the return. If these rows change later you will be asked again." />
            {ready && note.trim() !== ready && (
              <p>
                <button type="button" className="btn btn-link btn-sm" onClick={() => setNote(ready)}>
                  Use “{ready}”
                </button>
              </p>
            )}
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

/** Tax rounded to the paisa: nothing is wrong and nothing is asked, so it is one closed line, not a check to go through. */
function RoundingNote({ findings }: { findings: Finding[] }) {
  if (findings.length === 0) return null;
  return (
    <details className="earlier rest rounding">
      <summary>
        <span className="tick" aria-hidden="true">
          ✓
        </span>{" "}
        {findings.length === 1 ? "1 tax amount is" : `${findings.length} tax amounts are`} rounded to the paisa. Nothing to do.
      </summary>
      <p>Tax is charged in whole paise, so it can be a tiny bit more or less than the exact percentage. Your return has the tax shown on your invoices and reports.</p>
      <ul tabIndex={0} aria-label="Tax amounts rounded to the paisa">
        {findings.map((f) => (
          <li key={f.subject_fp}>{f.message}</li>
        ))}
      </ul>
    </details>
  );
}

/** Everything still to fix, all of it at once, with the first one open; what needs nothing is folded away under it. */
function ChecksPanel({ d, businessId, instanceId, canAccept, canFix, left, table13IsAStep }: { d: ReturnDetail; businessId: string; instanceId: string; canAccept: boolean; canFix: boolean; left: number; table13IsAStep: boolean }) {
  const groups = d.finding_groups
    .filter((g) => !(table13IsAStep && g.code === TABLE13_CHECK))
    .sort((a, b) => (LEVEL[a.level]?.order ?? 9) - (LEVEL[b.level]?.order ?? 9) || a.code.localeCompare(b.code));
  const open = groups.filter((g) => g.level === "block" || (g.level === "warn" && g.count > (g.accepted ?? 0)));
  const rest = groups.filter((g) => !open.includes(g) && !isRounding(g));
  const row = (g: Group, first = false) => (
    <FindingGroup key={`${g.code}-${g.level}`} group={g} findings={d.findings} businessId={businessId} instanceId={instanceId} canAccept={canAccept} canFix={canFix} fill={d.to_fill} first={first} />
  );
  return (
    <Panel title="Fix the checks" aside={left > 0 ? <span className="chip chip-warn">{things(left)} to fix</span> : <span className="chip chip-ok">Nothing to fix</span>}>
      {open.length === 0 && left === 0 && (
        <div className="issue ok">
          <span className="ic" aria-hidden="true">
            ✓
          </span>
          <div className="tx">
            <b>{groups.length === 0 ? "The checks found nothing to look at." : "Nothing left to fix here."}</b>
          </div>
        </div>
      )}
      {open.map((g, i) => row(g, i === 0))}
      {rest.length > 0 && (
        <details className="earlier rest">
          <summary>{rest.length === 1 ? "1 more check that needs nothing from you" : `${rest.length} more checks that need nothing from you`}</summary>
          {rest.map((g) => row(g))}
        </details>
      )}
      <RoundingNote findings={d.findings.filter(isRounding)} />
    </Panel>
  );
}

/** What the file leaves out, for the person to enter on the portal, on the step where they make it (#933). */
function LeftOut({ flags }: { flags: ReturnDetail["ca_flags"] }) {
  const portal = flags.filter((f) => f.kind === "portal");
  const notes = flags.filter((f) => f.kind === "note");
  if (flags.length === 0) return null;
  return (
    <Panel title={portal.length > 0 ? "Not in this file" : "Good to know"}>
      <div className="pad left-out">
        {portal.length > 0 && <p>If you had any of these in this period, add them on the GST portal yourself. If you had none, there is nothing to do.</p>}
        {portal.length > 0 && (
          <ul>
            {portal.map((f) => (
              <li key={f.code}>{f.text}</li>
            ))}
          </ul>
        )}
        {notes.map((f) => (
          <p key={f.code} className="hint">
            {f.text}
          </p>
        ))}
      </div>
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
            <tr className="sum">
              <td data-label="Section">Total, each sale counted once</td>
              <td data-label="Rows" className="r num">—</td>
              <td data-label="Taxable value" className="r num">{amountOrDash(d.totals.liability.taxable_value)}</td>
              <td data-label="IGST" className="r num">{amountOrDash(d.totals.liability.igst)}</td>
              <td data-label="CGST" className="r num">{amountOrDash(d.totals.liability.cgst)}</td>
              <td data-label="SGST" className="r num">{amountOrDash(d.totals.liability.sgst)}</td>
              <td />
            </tr>
          </tbody>
        </table>
      </div>
      </Panel>
    </>
  );
}

const TAB_KEYS = ["contents", "checks", "documents", "file", "filed"];

/** One step's words in the step row: its number (a tick once it is done), its name and where it stands. */
function StepLabel({ n, title, text, done }: { n: number; title: string; text: string; done: boolean }) {
  return (
    <>
      <span className={done ? "n done" : "n"}>
        {done ? <span aria-hidden="true">✓</span> : n}
        {done && <span className="visually-hidden">Done:</span>}
      </span>
      <span className="w">
        <b>{title}</b>
        <span className="t">{text}</span>
      </span>
    </>
  );
}

/**
 * /b/:id/filing/:instanceId (R1-M7, R1-M8; #933). The return the server builds from the confirmed uploads and invoices, as
 * one row of steps: Your sales, Fix the checks, Documents issued (Table 13), Make the file and Mark as filed. The steps are
 * the page's only tabs, so the one that is highlighted is always the one on screen; a tick says a step is done. The page
 * opens on the first step that isn't. Nothing here changes how the return is worked out, the file, or the locking rules.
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
  // A file made on an earlier visit counts while the return is still what it was made from.
  const taken = useChanges(businessId, instanceId, Boolean(d?.export?.ready && !filed && canPrepareReturns(role)));
  useEffect(() => {
    if (job && d && job.madeFor !== d.fingerprint) setJob(null); // the return moved on: the old file is not this return's
  }, [d, job]);
  const top = useRef<HTMLDivElement>(null);

  const docsShown = listed && t13.isSuccess && t13.data.applies;
  const docsDone = !listed || (t13.isSuccess && (!t13.data.applies || (t13.data.confirmed && !t13.data.stale)));
  const left = thingsToFix(d?.finding_groups.map((g) => ({ code: g.code, level: g.level, accepted: (g.accepted ?? 0) >= g.count })) ?? [], docsShown) + (d?.debit_notes.notice ? 1 : 0);
  const fileMade = filed || made.data?.status === "ready" || Boolean(taken.data?.reference && taken.data.same);
  // Without ?tab, the page opens where the work is, chosen once when the return (and Table 13) have loaded, so a step
  // never changes under the person while they work.
  const settled = Boolean(d) && (!listed || !t13.isPending) && !taken.isLoading;
  const [opening, setOpening] = useState<number | null>(null);
  useEffect(() => {
    if (opening === null && settled) setOpening(TAB_KEYS.indexOf(filed || (left === 0 && docsDone && fileMade) ? "filed" : left > 0 ? "checks" : !docsDone && docsShown ? "documents" : "file"));
  }, [opening, settled, filed, left, docsDone, docsShown, fileMade]);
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
        ? `${things(left)} still to fix before the file can be made.`
        : undefined
      : filed
        ? "Filed on the portal and locked here."
        : left > 0
          ? `Fix ${things(left)}${docsShown && !docsDone ? ", confirm documents issued," : ""} then make the file.`
          : docsShown && !docsDone
            ? "Confirm documents issued, then make the file."
            : !fileMade
              ? "Make the file for the GST portal."
              : "Upload the file on the portal, then mark it filed.";
  const go = (key: string) => {
    setTab(TAB_KEYS.indexOf(key));
    top.current?.scrollIntoView?.({ block: "nearest" }); // on a phone the button is at the foot of a long step
  };
  const steps: { key: string; title: string; text: string; done: boolean; panel: ReactNode }[] = d
    ? [
        {
          key: "contents",
          title: "Your sales",
          text: d.members_count === 0 ? "No sales in it" : d.members_count === 1 ? "1 invoice or note" : `${d.members_count} invoices and notes`,
          done: true,
          panel: <Contents d={d} businessId={businessId} instanceId={instanceId} />,
        },
        {
          key: "checks",
          title: "Fix the checks",
          text: left > 0 ? `${things(left)} to fix` : "Nothing to fix",
          done: left === 0,
          panel: (
            <>
              {d.debit_notes.notice && <Banner tone="error">{d.debit_notes.notice}</Banner>}
              <ChecksPanel d={d} businessId={businessId} instanceId={instanceId} canAccept={canPrepareReturns(role) && !filed} canFix={canEditSettings(role) && !filed} left={left} table13IsAStep={docsShown} />
            </>
          ),
        },
        ...(docsShown
          ? [
              {
                key: "documents",
                title: "Documents issued",
                text: docsDone ? "Confirmed" : "To confirm",
                done: docsDone,
                panel: <Table13Panel businessId={businessId} instanceId={instanceId} t={t13} />,
              },
            ]
          : []),
        {
          key: "file",
          title: "Make the file",
          text: fileMade ? "File made" : d.export?.ready ? "Ready to make" : "For the GST portal",
          done: fileMade,
          panel: (
            <>
              <div className="grid2">
                {d.export && !filed ? (
                  <ExportPanel
                    businessId={businessId}
                    instanceId={instanceId}
                    gate={d.export}
                    fingerprint={d.fingerprint}
                    job={job}
                    onJob={setJob}
                    guideHref={`/b/${businessId}/filing/${instanceId}/portal-guide`}
                    formLabel={d.instance.form === "IFF" ? "IFF" : "GSTR-1"}
                    before={[
                      ...(left > 0 ? [{ label: `Fix ${things(left)}`, go: () => go("checks") }] : []),
                      ...(docsShown && !docsDone ? [{ label: "Confirm documents issued", go: () => go("documents") }] : []),
                    ]}
                  />
                ) : (
                  <section className="dl" aria-labelledby="file">
                    <h2 id="file">Your {form} file</h2>
                    <p>{filed ? "This return is filed and locked. The file kept when you filed is on the Mark as filed step." : "There is no file to make for this return."}</p>
                  </section>
                )}
                <TotalsPanel totals={d.totals} banner={d.banner} />
              </div>
              <LeftOut flags={d.ca_flags} />
            </>
          ),
        },
        {
          key: "filed",
          title: "Mark as filed",
          text: filed ? "Filed and locked" : "After the portal",
          done: filed,
          panel: <FiledPanel businessId={businessId} instance={d.instance} role={role} offerSubmitted />,
        },
      ]
    : [];
  // A step that is not offered (Documents issued after filing) opens Make the file instead.
  const visible = steps.map((s) => s.key);
  const at = visible.indexOf(visible.includes(TAB_KEYS[tab]) ? TAB_KEYS[tab] : "file");
  const tabs = steps.map((s, i) => ({
    key: s.key,
    label: <StepLabel n={i + 1} title={s.title} text={s.text} done={s.done} />,
    panel: (
      <>
        {s.panel}
        {!filed && s.done && i < steps.length - 1 && (
          <div className="next">
            <Button onClick={() => go(steps[i + 1].key)}>Next: {steps[i + 1].title}</Button>
          </div>
        )}
      </>
    ),
  }));

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page page-wide ledger">
        {detail.isPending && <Loading query={detail} />}
        {detail.isError && <Banner tone="error">We couldn't load this return. {errorText(detail.error)}</Banner>}
        {d && (
          <div ref={top}>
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
            {settled && <Tabs steps label={`Steps for ${form} ${d.instance.period_label}`} tabs={tabs} current={at} onChange={(i) => setTab(TAB_KEYS.indexOf(visible[i]))} keepMounted />}
          </div>
        )}
      </main>
    </>
  );
}
