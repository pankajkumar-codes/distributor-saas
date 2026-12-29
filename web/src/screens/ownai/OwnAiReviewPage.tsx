import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { errorText } from "../../api/errors";
import { canUpload, canViewUploads } from "../../auth/roles";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { Field } from "../../kit/Field";
import { Loading } from "../../kit/Loading";
import { NoAccess } from "../../kit/NoAccess";
import { NotFound } from "../../kit/NotFound";
import { PageHead } from "../../kit/PageHead";
import { Tabs } from "../../kit/Tabs";
import { TopBar } from "../../kit/TopBar";
import { PreviewButton } from "../preview/PreviewButton";
import { isoDate } from "../purchases/ReviewPage";
import { PRACTICE_READER, TEXT_READER, checkInvoice, useAiDraft, useConfirmAiDraft, useSetAsideAiDraft, type AiDraft, type CheckOut, type Confirmed, type InvoiceIn } from "./useOwnAi";
import { TEXT_MAX } from "../../kit/limits";

const DOC_TYPES = ["Invoice", "Credit note", "Debit note"] as const;
type DocType = (typeof DOC_TYPES)[number];

export type Head = {
  docType: DocType;
  number: string;
  date: string;
  buyer: string;
  place: string;
  total: string;
  original: string;
  originalDate: string;
};
export type Line = { hsn: string; quantity: string; unit: string; taxable: string; rate: string; igst: string; cgst: string; sgst: string; cess: string; unclear: string[] };

const blankLine = (): Line => ({ hsn: "", quantity: "", unit: "", taxable: "", rate: "", igst: "", cgst: "", sgst: "", cess: "", unclear: [] });

export function startingState(d: AiDraft): { head: Head; lines: Line[] } {
  const lines = d.lines.map((l) => ({
    hsn: l.hsn ?? "",
    quantity: l.quantity ?? "",
    unit: l.unit ?? "",
    taxable: l.taxable_value ?? "",
    rate: l.gst_rate ?? "",
    igst: l.igst ?? "",
    cgst: l.cgst ?? "",
    sgst: l.sgst ?? "",
    cess: l.cess ?? "",
    unclear: l.unclear,
  }));
  return {
    head: {
      docType: (DOC_TYPES as readonly string[]).includes(d.doc_type ?? "") ? (d.doc_type as DocType) : "Invoice",
      number: d.doc_number ?? "",
      date: isoDate(d.doc_date),
      buyer: d.buyer_gstin ?? "",
      place: d.place_of_supply ?? "",
      total: d.invoice_total ?? "",
      original: d.original_number ?? "",
      originalDate: "",
    },
    lines: lines.length ? lines : [blankLine()],
  };
}

const zero = (v: string) => v.trim() || "0";

/** Exactly what is on the screen; nothing is worked out for the seller. */
export function invoiceBody(head: Head, lines: Line[]): InvoiceIn {
  const note = head.docType !== "Invoice";
  return {
    doc_type: head.docType,
    doc_number: head.number.trim(),
    doc_date: head.date,
    buyer_gstin: head.buyer.trim() || null,
    place_of_supply: head.place.trim(),
    invoice_total: head.total.trim() || null,
    original_number: note ? head.original.trim() || null : null,
    original_date: note ? head.originalDate || null : null,
    lines: lines.map((l) => ({
      hsn: l.hsn.trim(),
      quantity: l.quantity.trim(),
      unit: l.unit.trim(),
      taxable_value: l.taxable.trim(),
      gst_rate: l.rate.trim(),
      igst: zero(l.igst),
      cgst: zero(l.cgst),
      sgst: zero(l.sgst),
      cess: zero(l.cess),
    })),
  };
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export const monthName = (ym: string | null | undefined) => {
  const m = /^(\d{4})-(\d{2})$/.exec(ym ?? "");
  return m ? `${MONTHS[Number(m[2]) - 1]} ${m[1]}` : "";
};
const unclearProps = (unclear: string[], field: string) => (unclear.includes(field) ? { className: "unclear", describedBy: "unclear-note" } : {});

/** #732: one own sales invoice read by AI, to check against the paper and confirm into the return. */
export function OwnAiReviewPage() {
  const { businessId = "", draftId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const draft = useAiDraft(businessId, draftId);

  if (businesses.isPending || (business && draft.isPending)) {
    return (
      <main className="page" aria-busy="true">
        <Loading />
      </main>
    );
  }
  if (!business) return <NotFound />;
  if (!canViewUploads(business)) return <NoAccess businessId={businessId} />;
  if (draft.error?.status === 404) return <NotFound />;
  const d = draft.data;
  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page page-wide">
        <PageHead
          crumbs={[{ label: "Upload your reports", to: `/b/${businessId}/uploads` }, { label: "Check an invoice" }]}
          title="Check this invoice"
          sub={
            d?.reader === "none"
              ? "AI didn't read this one, so please type it in from the paper. Nothing goes into your return until you confirm."
              : d?.reader === TEXT_READER
                ? "Fields in amber are blank or unclear in the PDF. Nothing goes into your return until you confirm."
                : "Compare every field with the paper. Fields in amber were hard to read. Nothing goes into your return until you confirm."
          }
        >
          {d && <PreviewButton businessId={businessId} source={{ of: "own-ai-file", id: d.file_id }} name={d.file_name} className="" />}
        </PageHead>
        {draft.error && <Banner tone="error">{errorText(draft.error)}</Banner>}
        {d && d.reader === "none" && d.skip_message && <Banner>{d.skip_message}</Banner>}
        {d && d.reader !== "none" && !d.decision && (
          <Banner>
            {d.reader === PRACTICE_READER
              ? "Practice reading (demo only): these values are made up and do not come from your file. In the live app, AI reads your invoice here."
              : d.reader === TEXT_READER
                ? "Filled in from the text of your PDF. Type in anything left blank (in amber), such as a quantity the PDF doesn't print, and check the rest before you confirm."
                : "Read by AI from your file. AI can misread, so check every field against the paper before you confirm."}
          </Banner>
        )}
        {d && d.seller_gstin && business.gstin && d.seller_gstin.toUpperCase() !== business.gstin && (
          <Banner tone="error">
            The invoice shows seller GSTIN {d.seller_gstin}, not yours ({business.gstin}). Only your own sales invoices can be added here.
          </Banner>
        )}
        <span id="unclear-note" className="visually-hidden">
          Hard to read. Please check.
        </span>
        {d && <Review key={d.id} businessId={businessId} draft={d} mayEdit={canUpload(business.role)} />}
      </main>
    </>
  );
}

function Review({ businessId, draft, mayEdit }: { businessId: string; draft: AiDraft; mayEdit: boolean }) {
  const navigate = useNavigate();
  const start = startingState(draft);
  const [head, setHead] = useState(start.head);
  const [lines, setLines] = useState(start.lines);
  const [lineTab, setLineTab] = useState(0);
  const [checked, setChecked] = useState<CheckOut | null>(null);
  const [asPrinted, setAsPrinted] = useState(false);
  const [done, setDone] = useState<Confirmed | null>(null);
  const confirm = useConfirmAiDraft(businessId, draft.id);
  const setAside = useSetAsideAiDraft(businessId, draft.id);
  const decided = draft.decision !== null || done !== null;
  const headUnclear = draft.reader === "none" ? [] : draft.unclear;
  const setLine = (i: number, patch: Partial<Line>) => setLines((ls) => ls.map((l, n) => (n === i ? { ...l, ...patch } : l)));

  // The checks run on the server as the seller edits (after a short pause), so the screen and the confirm agree.
  const asked = useRef(0);
  const body = invoiceBody(head, lines);
  const bodyJson = JSON.stringify(body);
  useEffect(() => {
    if (decided || !/^\d{4}-\d{2}-\d{2}$/.test(head.date)) return;
    const n = ++asked.current;
    const t = setTimeout(() => {
      checkInvoice(businessId, draft.id, JSON.parse(bodyJson) as InvoiceIn)
        .then((res) => n === asked.current && setChecked(res))
        .catch(() => n === asked.current && setChecked(null)); // only a guide: the confirm checks again
    }, 400);
    return () => clearTimeout(t);
  }, [bodyJson, businessId, draft.id, decided, head.date]);
  useEffect(() => setAsPrinted(false), [bodyJson]); // a tick is for the amounts the seller saw

  if (done) {
    return (
      <>
        <Banner>
          Added to your return for {monthName(done.return_month)}: {done.lines} line{done.lines === 1 ? "" : "s"}.
        </Banner>
        <p>
          <Link to={`/b/${businessId}/uploads`}>Check the next invoice</Link> · <Link to={`/b/${businessId}/filing`}>Your GST filing</Link>
        </p>
      </>
    );
  }

  const findings = checked?.findings ?? [];
  const headFinding = (field: string) => findings.find((f) => f.line_no === null && f.field === field && f.level === "block")?.message;
  const lineFindings = (i: number) => findings.filter((f) => f.line_no === i + 1);
  const shownAtField = ["doc_number", "doc_date", "buyer_gstin", "place_of_supply", ...(head.docType !== "Invoice" ? ["original_number"] : [])];
  const general = findings.filter((f) => f.line_no === null && (f.level !== "block" || !shownAtField.includes(f.field ?? "")));
  const differences = findings.filter((f) => f.level === "difference");
  const blocked = checked?.blocked ?? false;
  const note = head.docType !== "Invoice";

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        confirm.mutate({ ...body, amounts_as_printed: asPrinted }, { onSuccess: setDone });
      }}
    >
      {draft.decision && <Banner>This invoice was {draft.decision === "set_aside" ? "set aside" : "confirmed"}. It can't be changed.</Banner>}
      <fieldset disabled={decided || !mayEdit} className="plain">
        <section className="panel" aria-label="Invoice">
          <div className="f6 pad">
            <div className="field">
              <label htmlFor="ai-doc-type">Document type</label>
              <select id="ai-doc-type" value={head.docType} onChange={(e) => setHead({ ...head, docType: e.target.value as DocType })}>
                {DOC_TYPES.map((t) => (
                  <option key={t}>{t}</option>
                ))}
              </select>
            </div>
            <Field maxLength={TEXT_MAX.docNumber} label="Invoice number" {...unclearProps(headUnclear, "doc_number")} value={head.number} onChange={(e) => setHead({ ...head, number: e.target.value })} error={headFinding("doc_number")} />
            <Field label="Invoice date" {...unclearProps(headUnclear, "doc_date")} type="date" value={head.date} onChange={(e) => setHead({ ...head, date: e.target.value })} error={headFinding("doc_date")} />
            <Field maxLength={TEXT_MAX.gstin} label="Buyer GSTIN (if registered)" {...unclearProps(headUnclear, "buyer_gstin")} value={head.buyer} onChange={(e) => setHead({ ...head, buyer: e.target.value })} error={headFinding("buyer_gstin")} />
            <Field maxLength={TEXT_MAX.place} label="Place of supply (state)" {...unclearProps(headUnclear, "place_of_supply")} value={head.place} onChange={(e) => setHead({ ...head, place: e.target.value })} error={headFinding("place_of_supply")} hint="The state's name or its two-digit GST code." />
            <Field maxLength={TEXT_MAX.amount} label="Invoice total (optional)" {...unclearProps(headUnclear, "invoice_total")} inputMode="decimal" value={head.total} onChange={(e) => setHead({ ...head, total: e.target.value })} />
            {note && (
              <>
                <Field maxLength={TEXT_MAX.docNumber} label="Original invoice number" value={head.original} onChange={(e) => setHead({ ...head, original: e.target.value })} error={headFinding("original_number")} />
                <Field label="Original invoice date (optional)" type="date" value={head.originalDate} onChange={(e) => setHead({ ...head, originalDate: e.target.value })} />
              </>
            )}
          </div>
        </section>

        <section className="panel lines-panel" aria-label="Lines">
          <div className="lines-add">
            <Button
              type="button"
              variant="secondary"
              className="btn-sm"
              onClick={() => {
                setLines((ls) => [...ls, blankLine()]);
                setLineTab(lines.length);
              }}
            >
              Add a line
            </Button>
          </div>
          <div className="pad">
            <Tabs
              label="Lines"
              current={Math.min(lineTab, lines.length - 1)}
              onChange={setLineTab}
              tabs={lines.map((l, i) => {
                const f = lineFindings(i);
                const err = (field: string) => f.find((x) => x.field === field && x.level === "block")?.message;
                const field = (label: string, key: keyof Omit<Line, "unclear">, name: string, decimal = true) => (
                  <Field maxLength={decimal ? TEXT_MAX.amount : key === "hsn" ? TEXT_MAX.hsn : TEXT_MAX.unit}
                    label={`${label}, line ${i + 1}`}
                    inputMode={decimal ? "decimal" : undefined}
                    value={l[key]}
                    onChange={(ev) => setLine(i, { [key]: ev.target.value } as Partial<Line>)}
                    {...unclearProps(l.unclear, name)}
                    error={err(name)}
                  />
                );
                return {
                  label: f.length > 0 ? `Line ${i + 1} (!)` : `Line ${i + 1}`,
                  panel: (
                    <fieldset key={i} className="plain">
                      <legend className="visually-hidden">Line {i + 1}</legend>
                      <div className="f6">
                        {field("HSN", "hsn", "hsn", false)}
                        {field("Quantity", "quantity", "quantity")}
                        {field("Unit", "unit", "unit", false)}
                        {field("Taxable value", "taxable", "taxable_value")}
                        {field("GST rate %", "rate", "gst_rate")}
                        {field("IGST", "igst", "igst")}
                        {field("CGST", "cgst", "cgst")}
                        {field("SGST", "sgst", "sgst")}
                        {field("Cess", "cess", "cess")}
                        {lines.length > 1 && !decided && (
                          <div className="field-end">
                            <Button
                              type="button"
                              variant="link"
                              onClick={() => {
                                setLines((ls) => ls.filter((_, n) => n !== i));
                                setLineTab(Math.max(0, i - 1));
                              }}
                            >
                              Remove line {i + 1}
                            </Button>
                          </div>
                        )}
                      </div>
                      {f.filter((x) => x.level !== "block" || !x.field).map((x) => (
                        <p key={x.code + x.field} className={x.level === "block" ? "error" : "hint warn"}>
                          {x.message}
                        </p>
                      ))}
                    </fieldset>
                  ),
                };
              })}
            />
          </div>
        </section>
      </fieldset>

      {general.length > 0 && (
        <Banner tone={general.some((g) => g.level === "block") ? "error" : "warn"}>
          {general.map((g) => (
            <span key={g.code} className="block">
              {g.message}
            </span>
          ))}
        </Banner>
      )}
      {checked?.return_month && !blocked && !decided && <p className="hint">Goes into: your GSTR-1 for {monthName(checked.return_month)}.</p>}
      {confirm.error && <Banner tone="error">{errorText(confirm.error)}</Banner>}
      {setAside.error && <Banner tone="error">{errorText(setAside.error)}</Banner>}
      {!decided && mayEdit && (
        <div className="savebar">
          {differences.length > 0 && (
            <label className="check">
              <input type="checkbox" checked={asPrinted} onChange={(e) => setAsPrinted(e.target.checked)} /> The invoice really shows these amounts
            </label>
          )}
          <Button type="submit" busy={confirm.isPending} disabled={blocked || (differences.length > 0 && !asPrinted)}>
            Confirm and add to my return
          </Button>
          <Button type="button" variant="secondary" busy={setAside.isPending} onClick={() => setAside.mutate(undefined, { onSuccess: () => navigate(`/b/${businessId}/uploads`) })}>
            Set this invoice aside
          </Button>
        </div>
      )}
    </form>
  );
}
