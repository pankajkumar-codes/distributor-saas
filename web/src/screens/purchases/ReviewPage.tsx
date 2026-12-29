import { useEffect, useRef, useState } from "react";
import { Link, useBlocker, useNavigate, useParams } from "react-router-dom";

import { errorText, type ApiError } from "../../api/errors";
import { canUpload, canViewPurchases } from "../../auth/roles";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { Banner } from "../../kit/Banner";
import { PRACTICE_READER, aiOutcomeText, readByAi } from "./usePurchases";
import { Button } from "../../kit/Button";
import { Field } from "../../kit/Field";
import { Loading } from "../../kit/Loading";
import { NotFound } from "../../kit/NotFound";
import { TopBar } from "../../kit/TopBar";
import { PageHead } from "../../kit/PageHead";
import { Tabs } from "../../kit/Tabs";
import { PURPOSES, PURPOSE_NAME, sectionPath, alreadyConfirmed, codeAvailable, useActiveProducts, useAddNoteWithoutBill, useConfirmDraft, useDiscardDraft, useDraft, type Confirmed, type Draft, type Purpose } from "./usePurchases";
import { PreviewButton } from "../preview/PreviewButton";
import { NoAccess } from "../../kit/NoAccess";
import { Dialog } from "../../kit/Dialog";
import { TEXT_MAX } from "../../kit/limits";
import { useStockOn } from "../stock/useStock";
import { addAmounts } from "../../format/money";
import { KIND_NAME, NoteForm, blankNote, noteWithoutBillBody } from "./NoteForm";

type Category = "taxable" | "exempt" | "nil_rated" | "non_gst";
const CATEGORIES: { value: Category; label: string }[] = [
  { value: "taxable", label: "Taxable" },
  { value: "exempt", label: "Exempt" },
  { value: "nil_rated", label: "Nil rated" },
  { value: "non_gst", label: "Non-GST" },
];

type LineState = {
  draftLineId: string | null;
  productId: string; // "" = create a new product from this line
  name: string;
  hsn: string;
  quantity: string;
  unit: string;
  taxable: string;
  rate: string;
  igst: string;
  cgst: string;
  sgst: string;
  cess: string;
  code: string;
  uqc: string;
  category: Category;
  rateFrom: string;
  codeFree: boolean | null;
  unclear: string[];
  match: { product_id: string; code: string; name: string } | null; // the one product with this line's name (D-129)
};

type Head = { gstin: string; supplierName: string; number: string; date: string; total: string; received?: string };

/** The reader writes DD-MM-YYYY; the date input wants YYYY-MM-DD. Anything else is left blank to type. */
const WARNING_TEXT = {
  tax_differs_from_rate: "the tax shown doesn't match the taxable value and rate",
  unit_differs_from_product: "the unit differs from the one on your product",
} as const;

export const isoDate = (read: string | null): string => {
  const m = /^(\d{2})-(\d{2})-(\d{4})$/.exec(read ?? "");
  return m ? `${m[3]}-${m[2]}-${m[1]}` : "";
};

const blankLine = (rateFrom: string): LineState => ({
  draftLineId: null, productId: "", name: "", hsn: "", quantity: "", unit: "", taxable: "", rate: "", igst: "", cgst: "", sgst: "", cess: "",
  code: "", uqc: "", category: "taxable", rateFrom, codeFree: null, unclear: [], match: null,
});

export function startingState(d: Draft): { head: Head; lines: LineState[] } {
  const date = isoDate(d.doc_date);
  const lines: LineState[] = d.lines.map((l) => ({
    ...blankLine(date),
    draftLineId: l.id,
    // A line named like exactly one of your products goes into it (D-129); the business sees the match and can change it.
    productId: l.match?.product_id ?? "",
    match: l.match ?? null,
    name: l.description ?? "", // as read from the bill (#429): offered for the business to check, never saved unseen
    hsn: l.hsn ?? "",
    quantity: l.quantity ?? "",
    unit: l.unit ?? "",
    uqc: /^[A-Z]{3}$/.test(l.unit ?? "") ? (l.unit ?? "") : "",
    taxable: l.taxable_value ?? "",
    rate: l.gst_rate ?? "",
    igst: l.igst ?? "",
    cgst: l.cgst ?? "",
    sgst: l.sgst ?? "",
    cess: l.cess ?? "",
    unclear: l.unclear,
  }));
  return {
    head: { gstin: d.supplier_gstin ?? "", supplierName: d.supplier_name ?? "", number: d.doc_number ?? "", date, total: d.invoice_total ?? "" },
    lines: lines.length ? lines : [blankLine(date)],
  };
}

const zero = (v: string) => v.trim() || "0";

/**
 * A field the reader found hard to read (#412) gets an amber border, and its note is read out with the field. The
 * note is not drawn under each field: many unclear fields would push the page past one screen. The page's sub text
 * explains the border once.
 */
export const UNCLEAR_NOTE = "Hard to read. Please check.";
export const check = (unclear: string[], field: string) => (unclear.includes(field) ? { className: "unclear", describedBy: "unclear-note" } : {});
const anyUnclear = (d: Draft) => d.reader !== "none" && (d.unclear.length > 0 || d.lines.some((l) => l.unclear.length > 0));

/** The body the server confirms: exactly what is on the screen. Nothing is worked out for the business. A setup or
 * business-use bill (D-129) sends no product: its lines are recorded only, and HSN (or SAC) and quantity may be blank. */
export function confirmBody(head: Head, lines: LineState[], purpose: Purpose = "resale", reverseCharge = false) {
  const stock = purpose === "resale";
  return {
    purpose,
    reverse_charge: reverseCharge,
    supplier_gstin: head.gstin.trim(),
    supplier_name: head.supplierName.trim() || null,
    doc_number: head.number.trim(),
    doc_date: head.date,
    // When the goods arrived, if later than the bill (#550): the GSTR-3B worksheet counts the bill's tax in that month.
    received_on: head.received?.trim() || null,
    invoice_total: head.total.trim() || null,
    lines: lines.map((l) => ({
      draft_line_id: l.draftLineId,
      product_id: stock ? l.productId || null : null,
      new_item: !stock || l.productId
        ? null
        : {
            code: l.code.trim(),
            uqc: l.uqc.trim().toUpperCase(),
            tax_category: l.category,
            gst_rate: l.category === "taxable" ? l.rate.trim() || null : null,
            rate_valid_from: l.category === "taxable" ? l.rateFrom || null : null,
            has_cess: false,
          },
      product_name: l.name.trim(),
      hsn: stock ? l.hsn.trim() : l.hsn.trim() || null,
      quantity: stock ? l.quantity.trim() : l.quantity.trim() || null,
      unit: l.unit.trim() || null,
      taxable_value: l.taxable.trim(),
      gst_rate: zero(l.rate),
      igst: zero(l.igst),
      cgst: zero(l.cgst),
      sgst: zero(l.sgst),
      cess: zero(l.cess),
    })),
  };
}

const DUPLICATE_TEXT = "You've already confirmed this invoice from this supplier. Use Set this invoice aside below instead of typing it in again.";

/** The review screen (R2-M2): what we read, ready to correct, and nothing is added until you confirm. */
export function ReviewPage() {
  const { businessId = "", draftId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const draft = useDraft(businessId, draftId);
  const [purpose, setPurpose] = useState<Purpose | null>(null); // null: the section the bill was uploaded under
  const shown: Purpose = purpose ?? draft.data?.purpose ?? "resale";
  // Bill or note (#890): a file the reader saw as a note opens as one; it can be switched before it is recorded.
  const [noteChoice, setNoteChoice] = useState<{ id: string; note: boolean } | null>(null);

  if (businesses.isPending || (business && draft.isPending)) {
    return (
      <main className="page" aria-busy="true">
        <Loading />
      </main>
    );
  }
  if (!business) return <NotFound />;
  if (!canViewPurchases(business)) return <NoAccess businessId={businessId} />;
  if (draft.error?.status === 404) return <NotFound />;
  const d = draft.data;
  const asNote = d ? (noteChoice?.id === d.id ? noteChoice.note : d.decision === "noted" || (d.decision === null && looksLikeNote(d))) : false;
  const mayNote = Boolean(d && d.decision === null && canUpload(business.role));
  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page page-wide">
        <PageHead
          crumbs={[
            { label: "Sell" },
            { label: "Purchase invoices", to: `/b/${businessId}/purchases` },
            { label: PURPOSE_NAME[shown], to: sectionPath(businessId, shown) },
            { label: "Check" },
          ]}
          title="Check this invoice"
          sub={<>{`${
            draft.data?.reader === "none" && aiOutcomeText(draft.data.ai_outcome)
              ? `${aiOutcomeText(draft.data.ai_outcome)} Please type it in from the paper. Nothing counts until you confirm.`
              : draft.data?.reader === "none"
              ? "We couldn't read this one, so please type it in from the paper. The file is kept to check against. Nothing counts until you confirm."
              : draft.data && anyUnclear(draft.data)
                ? "Compare with the paper. Fields in amber were hard to read. Nothing counts until you confirm."
                : "Compare with the paper. Nothing counts until you confirm."
          }${shown === "business_use" ? " A setup or business-use bill adds nothing to your products or stock. Its tax shows on your GSTR-3B worksheet." : ""}${
            shown === "marketplace_fees" ? " A marketplace fee bill adds nothing to your products or stock. Its tax shows on your GSTR-3B worksheet." : ""}`}
          {draft.data && <>{" "}<PreviewButton businessId={businessId} source={{ of: "purchase-file", id: draft.data.file_id }} name={draft.data.file_name} inRow />{mayNote && !asNote && " ·"}</>}
          {/* In the line under the title, not the save bar, so the check screen still fits one laptop screen. */}
          {mayNote && !asNote && (
            <>
              {" "}
              <Button type="button" variant="link" onClick={() => setNoteChoice({ id: d!.id, note: true })}>
                It's a credit or debit note
              </Button>
            </>
          )}</>}
        />
        {draft.error && <Banner tone="error">{errorText(draft.error)}</Banner>}
        {draft.data && readByAi(draft.data.reader) && !draft.data.decision && (
          <Banner>
            {draft.data.reader === PRACTICE_READER
              ? "Practice reading (demo only): these values are made up and do not come from your photo. In the live app, AI reads your bill here."
              : "Read by AI from your photo or scan. AI can misread, so check every field against the paper before you confirm."}
          </Banner>
        )}
        {/* A bill nothing read says why in the line under the title, so the page still fits one screen; a partly
            read bill says it here. */}
        {draft.data && draft.data.reader !== "none" && !draft.data.decision && aiOutcomeText(draft.data.ai_outcome) && (
          <Banner tone="warn">{aiOutcomeText(draft.data.ai_outcome)}</Banner>
        )}
        <span id="unclear-note" className="visually-hidden">
          {UNCLEAR_NOTE}
        </span>
        {draft.data && <BillOrNote key={draft.data.id} businessId={businessId} draft={draft.data} mayEdit={canUpload(business.role)} purpose={shown} onPurpose={setPurpose} asNote={asNote} onAsNote={(note) => setNoteChoice({ id: draft.data!.id, note })} />}
      </main>
    </>
  );
}

/** A note file the reader saw as one (#890) opens as a note; any file can be switched between bill and note before it is recorded. */
const looksLikeNote = (d: Draft) => /credit|debit/i.test(d.doc_type ?? "");

function BillOrNote(props: { businessId: string; draft: Draft; mayEdit: boolean; purpose: Purpose; onPurpose: (p: Purpose) => void; asNote: boolean; onAsNote: (note: boolean) => void }) {
  const { asNote, onAsNote, ...rest } = props;
  if (asNote) return <DraftNote {...rest} onBill={() => onAsNote(false)} />;
  return <Review {...rest} />;
}

/** The amounts of a draft's lines added up, for the note's own figures. Only a starting point: the business checks them. */
function draftTotals(d: Draft) {
  const sum = (pick: (l: Draft["lines"][number]) => string | null) => {
    const got = d.lines.map(pick).filter((x): x is string => Boolean(x && x.trim()));
    try {
      return got.length ? addAmounts(got) : "";
    } catch {
      return ""; // something unreadable: leave the box for the business to fill
    }
  };
  return { taxable_value: sum((l) => l.taxable_value), igst: sum((l) => l.igst), cgst: sum((l) => l.cgst), sgst: sum((l) => l.sgst), cess: sum((l) => l.cess) };
}

/** #965: what the lines come to with their tax, when it differs from the invoice total typed or read; null when they
 * agree, or while either side is incomplete or not an amount. Added as whole paise, never through Number. */
export function linesDiffer(total: string, lines: Pick<LineState, "taxable" | "igst" | "cgst" | "sgst" | "cess">[]): string | null {
  if (!total.trim() || !lines.length || lines.some((l) => !l.taxable.trim())) return null;
  try {
    const sum = addAmounts(lines.flatMap((l) => [l.taxable, l.igst, l.cgst, l.sgst, l.cess].filter((x) => x.trim())));
    return addAmounts([sum, `-${total.trim().replace(/^-/, "")}`]) === "0.00" || total.trim().startsWith("-") ? null : sum;
  } catch {
    return null;
  }
}

function DraftNote({ businessId, draft, mayEdit, purpose, onBill }: { businessId: string; draft: Draft; mayEdit: boolean; purpose: Purpose; onBill: () => void }) {
  const record = useAddNoteWithoutBill(businessId, draft.id);
  const head = startingState(draft).head;
  const kind = /debit/i.test(draft.doc_type ?? "") ? "debit" : "credit";
  const [done, setDone] = useState<string | null>(null);
  const decided = draft.decision !== null || done !== null;
  return (
    <section className="panel" aria-label="Supplier note">
      {draft.decision === "noted" && <Banner>This file was recorded as a supplier note. It can't be changed.</Banner>}
      {done && (
        <Banner>
          {done} <Link to={`/b/${businessId}/purchase-notes`}>See your supplier notes</Link>
        </Banner>
      )}
      {!decided && (
        <p className="pad">
          A credit note takes its tax off your GSTR-3B input tax, and a debit note adds to it. It never changes your stock.{" "}
          {mayEdit && (
            <Button type="button" variant="link" onClick={onBill}>
              It's a bill, not a note
            </Button>
          )}
        </p>
      )}
      <NoteForm
        initial={blankNote({ kind, gstin: head.gstin, name: head.supplierName, number: head.number, date: head.date, original: draft.original_number ?? "", purpose, amounts: draftTotals(draft) })}
        pending={record.isPending}
        error={record.error}
        disabled={decided || !mayEdit}
        submitLabel={(v) => `Record this ${v.kind} note`}
        onSubmit={(v) =>
          record.mutate(noteWithoutBillBody(v), {
            onSuccess: (n) =>
              setDone(
                `${KIND_NAME[n.kind]} ${n.note_number} recorded${n.review_id ? ` on bill ${n.doc_number}` : ""}.` +
                  // #965: the invoice it names isn't a bill here, so the note stands on its own
                  (!n.review_id && v.original.trim() ? ` Invoice ${v.original.trim()} isn't in Kartaa, so the note is kept on its own.` : ""),
              ),
          })
        }
      />
    </section>
  );
}

function Review({ businessId, draft, mayEdit, purpose, onPurpose }: { businessId: string; draft: Draft; mayEdit: boolean; purpose: Purpose; onPurpose: (p: Purpose) => void }) {
  const stock = purpose === "resale";
  const stockOn = useStockOn(businessId); // #800: a bill adds to stock only while the business tracks it
  const [reverseCharge, setReverseCharge] = useState(false);
  const navigate = useNavigate();
  const start = startingState(draft);
  const [head, setHead] = useState(start.head);
  // A blank draft (no reader) marks every field unclear; its sub text already says to type it all in.
  const headCheck = (field: string) => (draft.reader === "none" ? {} : check(draft.unclear, field));
  const [lines, setLines] = useState(start.lines);
  const [done, setDone] = useState<Confirmed | null>(null);
  const [lineTab, setLineTab] = useState(0);
  const differ = linesDiffer(head.total, lines);
  const confirm = useConfirmDraft(businessId, draft.id);
  const discard = useDiscardDraft(businessId, draft.id);
  const products = useActiveProducts(businessId, mayEdit); // the choices of a list only an editor uses
  const decided = draft.decision !== null || done !== null;
  const setLine = (i: number, patch: Partial<LineState>) => setLines((ls) => ls.map((l, n) => (n === i ? { ...l, ...patch } : l)));
  const fieldError = (e: ApiError | null, field: string) => (e?.field === field ? e.message : undefined);
  const refused = confirm.error;
  // The server's own words for an empty date are about date formats; on a photo the reader often leaves it empty (#807).
  const err: ApiError | null = refused?.field === "doc_date" && !head.date ? { ...refused, message: "Enter the invoice date.", fix: "Enter the invoice date, then confirm." } : refused;

  // #644: typed values live only on this screen, and a confirm still on its way is cancelled by leaving. So while the
  // form has unsaved edits or a confirm is being sent, leaving asks first: our own dialog for a move inside the app, the
  // browser's own question for a reload, a closed tab or another site. The values are not kept in the browser.
  const [startPurpose] = useState(purpose);
  const startJson = useRef(JSON.stringify([start.head, start.lines, false]));
  const edited = JSON.stringify([head, lines, reverseCharge]) !== startJson.current || purpose !== startPurpose;
  const leaving = useRef(false); // a discard leaves on purpose
  const guard = mayEdit && !decided && (edited || confirm.isPending);
  const blocker = useBlocker(({ currentLocation, nextLocation }) => guard && !leaving.current && currentLocation.pathname !== nextLocation.pathname);
  useEffect(() => {
    if (blocker.state === "blocked" && !guard) blocker.proceed(); // the confirm finished while the question was up
  }, [blocker, guard]);
  useEffect(() => {
    if (!guard) return;
    const ask = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = ""; // older browsers need this as well to ask
    };
    window.addEventListener("beforeunload", ask);
    return () => window.removeEventListener("beforeunload", ask);
  }, [guard]);
  const leaveQuestion = blocker.state === "blocked" && (
    <Dialog
      title="Leave without confirming?"
      sub={
        confirm.isPending
          ? "We're still sending this bill. If you leave now, it may not be saved."
          : "What you typed on this bill isn't saved. If you leave, it's lost and the bill stays waiting to be checked."
      }
      onClose={() => blocker.reset()}
      footer={
        <>
          <Button type="button" onClick={() => blocker.reset()}>
            Stay on this page
          </Button>
          <Button type="button" variant="secondary" onClick={() => blocker.proceed()}>
            Leave anyway
          </Button>
        </>
      }
    >
      {null}
    </Dialog>
  );

  // #645: say a bill is a duplicate as soon as its supplier, number and date are typed, not after every line.
  const [duplicate, setDuplicate] = useState(false);
  const checkDuplicate = async () => {
    const [gstin, number, date] = [head.gstin.trim(), head.number.trim(), head.date];
    if (!gstin || !number || !/^\d{4}-\d{2}-\d{2}$/.test(date)) return;
    try {
      setDuplicate(await alreadyConfirmed(businessId, gstin, number, date));
    } catch {
      setDuplicate(false); // only a hint: the confirm still refuses a duplicate
    }
  };
  const setHeadKey = (patch: Partial<typeof head>) => {
    // A line's "GST rate applies from" follows the invoice date while it is empty or still the old date (#894): a blank
    // draft (a scan nothing could read) otherwise leaves every line's date empty and the confirm refuses it.
    if (patch.date !== undefined && patch.date !== head.date) {
      const was = head.date;
      setLines((ls) => ls.map((l) => (!l.rateFrom || l.rateFrom === was ? { ...l, rateFrom: patch.date as string } : l)));
    }
    setHead({ ...head, ...patch });
    setDuplicate(false); // asked again when the field is left
  };

  const checkCode = async (i: number) => {
    const code = lines[i].code.trim();
    if (!code) return;
    try {
      setLine(i, { codeFree: await codeAvailable(businessId, code) });
    } catch {
      setLine(i, { codeFree: null }); // the confirm still refuses a taken code
    }
  };

  if (done && (done.purpose === "business_use" || done.purpose === "marketplace_fees")) {
    return (
      <>
        <Banner>
          Confirmed. {done.line_count} line{done.line_count === 1 ? "" : "s"} recorded. Nothing was added to your products or stock. The tax shows on your GSTR-3B
          worksheet for the month of the bill.
        </Banner>
        {done.warnings.length > 0 && (
          <Banner>
            Saved, but worth a look:
            {done.warnings.map((w) => ` line ${w.line_no}: ${WARNING_TEXT[w.code]}.`)}
          </Banner>
        )}
        <p>
          <Link to={sectionPath(businessId, done.purpose)}>More {done.purpose === "marketplace_fees" ? "marketplace fee bills" : "setup and business-use bills"}</Link>
        </p>
      </>
    );
  }
  if (done) {
    const needPrice = done.received.filter((r) => r.price_needed).length;
    const matched = done.received.filter((r) => !r.created_product).length;
    return (
      <>
        <Banner>
          Confirmed. {done.line_count} line{done.line_count === 1 ? "" : "s"} added to your products{stockOn ? " and stock" : ""}
          {matched > 0 && ` (${matched} to product${matched === 1 ? "" : "s"} you already had)`}.
          {needPrice > 0 && ` ${needPrice} still need${needPrice === 1 ? "s" : ""} a selling price per 1 qty.`}
        </Banner>
        {done.warnings.length > 0 && (
          <Banner>
            Saved, but worth a look:
            {done.warnings.map((w) => ` line ${w.line_no}: ${WARNING_TEXT[w.code]}.`)}
          </Banner>
        )}
        <p>
          <Link to={`/b/${businessId}/products`}>See your products</Link> · <Link to={`/b/${businessId}/purchases`}>More purchase invoices</Link>
        </p>
      </>
    );
  }

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        confirm.mutate(confirmBody(head, lines, purpose, reverseCharge), {
          onSuccess: setDone,
          onError: (e) => {
            const at = /^lines\.(\d+)\./.exec(e.field ?? "");
            if (at) setLineTab(Number(at[1])); // show the line the problem is on
          },
        });
      }}
    >
      {draft.decision && <Banner>This invoice was {draft.decision}. It can't be changed.</Banner>}
      <fieldset disabled={decided || !mayEdit} className="plain">
        <section className="panel" aria-label="Supplier invoice">
        <div className="f6 pad">
        <Field maxLength={TEXT_MAX.gstinTyped} label="Supplier GSTIN" {...headCheck("supplier_gstin")} value={head.gstin} onChange={(e) => setHeadKey({ gstin: e.target.value })} onBlur={checkDuplicate} error={fieldError(err, "supplier_gstin")} />
        <Field maxLength={TEXT_MAX.purchaseText} label="Supplier name (optional)" value={head.supplierName} onChange={(e) => setHead({ ...head, supplierName: e.target.value })} />
        <Field maxLength={TEXT_MAX.docNumber} label="Invoice number" {...headCheck("doc_number")} value={head.number} onChange={(e) => setHeadKey({ number: e.target.value })} onBlur={checkDuplicate} error={fieldError(err, "doc_number") ?? (duplicate ? DUPLICATE_TEXT : undefined)} />
        <Field label="Invoice date" {...headCheck("doc_date")} type="date" value={head.date} onChange={(e) => setHeadKey({ date: e.target.value })} onBlur={checkDuplicate} error={fieldError(err, "doc_date")} />
        <Field maxLength={TEXT_MAX.amount} label="Invoice total (optional)" {...headCheck("invoice_total")} inputMode="decimal" value={head.total} onChange={(e) => setHead({ ...head, total: e.target.value })} error={fieldError(err, "invoice_total")} hint={differ === null ? undefined : `The lines come to ₹${differ} with tax. Check them.`} />
        <Field label="Received on (optional)" type="date" value={head.received ?? ""} onChange={(e) => setHead({ ...head, received: e.target.value })} error={fieldError(err, "received_on")} title="When the goods arrived, if after the bill date. The tax counts in that month on your GSTR-3B worksheet." />
        </div>
        </section>

        <section className="panel lines-panel" aria-label="Lines">
        <div className="lines-add">
          <Button
            type="button"
            variant="secondary"
            className="btn-sm"
            onClick={() => {
              setLines((ls) => [...ls, blankLine(head.date)]);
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
          const e = (f: string) => fieldError(err, `lines.${i}.${f}`);
          return {
            label: l.name.trim() ? `${i + 1}. ${l.name.trim().slice(0, 24)}` : `Line ${i + 1}`,
            panel: (
            <fieldset key={i} className="plain">
              <legend className="visually-hidden">Line {i + 1}</legend>
              <div className="f6">
              <Field maxLength={TEXT_MAX.purchaseText} label={stock ? `Product name, line ${i + 1}` : `What it is, line ${i + 1}`} value={l.name} onChange={(ev) => setLine(i, { name: ev.target.value })} {...check(l.unclear, "product_name")} error={e("product_name")} />
              <Field maxLength={TEXT_MAX.hsn} label={stock ? `HSN, line ${i + 1}` : `HSN or SAC (optional), line ${i + 1}`} value={l.hsn} onChange={(ev) => setLine(i, { hsn: ev.target.value })} {...check(l.unclear, "hsn")} error={e("hsn")} />
              <Field maxLength={TEXT_MAX.amount} label={stock ? `Quantity, line ${i + 1}` : `Quantity (optional), line ${i + 1}`} inputMode="decimal" value={l.quantity} onChange={(ev) => setLine(i, { quantity: ev.target.value })} {...check(l.unclear, "quantity")} error={e("quantity")} />
              <Field maxLength={TEXT_MAX.unit} label={`Unit, line ${i + 1}`} value={l.unit} onChange={(ev) => setLine(i, { unit: ev.target.value })} {...check(l.unclear, "unit")} error={e("unit")} />
              <Field maxLength={TEXT_MAX.amount} label={`Taxable value, line ${i + 1}`} inputMode="decimal" value={l.taxable} onChange={(ev) => setLine(i, { taxable: ev.target.value })} {...check(l.unclear, "taxable_value")} error={e("taxable_value")} />
              <Field maxLength={TEXT_MAX.amount} label={`GST rate %, line ${i + 1}`} inputMode="decimal" value={l.rate} onChange={(ev) => setLine(i, { rate: ev.target.value })} {...check(l.unclear, "gst_rate")} error={e("gst_rate")} />
              <Field maxLength={TEXT_MAX.amount} label={`IGST, line ${i + 1}`} inputMode="decimal" value={l.igst} onChange={(ev) => setLine(i, { igst: ev.target.value })} {...check(l.unclear, "igst")} error={e("igst")} />
              <Field maxLength={TEXT_MAX.amount} label={`CGST, line ${i + 1}`} inputMode="decimal" value={l.cgst} onChange={(ev) => setLine(i, { cgst: ev.target.value })} {...check(l.unclear, "cgst")} error={e("cgst")} />
              <Field maxLength={TEXT_MAX.amount} label={`SGST, line ${i + 1}`} inputMode="decimal" value={l.sgst} onChange={(ev) => setLine(i, { sgst: ev.target.value })} {...check(l.unclear, "sgst")} error={e("sgst")} />
              <Field maxLength={TEXT_MAX.amount} label={`Cess, line ${i + 1}`} inputMode="decimal" value={l.cess} onChange={(ev) => setLine(i, { cess: ev.target.value })} {...check(l.unclear, "cess")} error={e("cess")} />

              {stock && (
              <div className="field">
                <label htmlFor={`product-${i}`}>Add line {i + 1} to</label>
                <select id={`product-${i}`} value={l.productId} aria-describedby={l.match && l.productId === l.match.product_id ? `matched-${i}` : undefined} onChange={(ev) => setLine(i, { productId: ev.target.value })}>
                  <option value="">A new product</option>
                  {l.match && !products.data?.some((p) => p.id === l.match?.product_id) && (
                    <option value={l.match.product_id}>
                      {l.match.code} {l.match.name}
                    </option>
                  )}
                  {products.data?.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.code} {p.name}
                    </option>
                  ))}
                </select>
                {l.match && l.productId === l.match.product_id && (
                  <p id={`matched-${i}`} className="hint">
                    Same name as your product {l.match.code}. Confirming adds the quantity to it.
                  </p>
                )}
              </div>
              )}
              {stock && !l.productId && (
                <>
                  <Field maxLength={TEXT_MAX.productCode}
                    label={`Product code, line ${i + 1}`}
                    value={l.code}
                    onChange={(ev) => setLine(i, { code: ev.target.value, codeFree: null })}
                    onBlur={() => checkCode(i)}
                    error={e("code") ?? (l.codeFree === false ? "Another product already uses this code" : undefined)}
                    hint={l.codeFree === true ? "This code is free." : undefined}
                  />
                  <Field maxLength={TEXT_MAX.uqc} label={`Unit code (UQC), line ${i + 1}`} value={l.uqc} onChange={(ev) => setLine(i, { uqc: ev.target.value })} placeholder="PCS, NOS, KGS…" error={e("uqc")} />
                  <div className="field">
                    <label htmlFor={`cat-${i}`}>Tax category, line {i + 1}</label>
                    <select id={`cat-${i}`} value={l.category} onChange={(ev) => setLine(i, { category: ev.target.value as Category })}>
                      {CATEGORIES.map((c) => (
                        <option key={c.value} value={c.value}>
                          {c.label}
                        </option>
                      ))}
                    </select>
                  </div>
                  {l.category === "taxable" && (
                    <Field label={`GST rate applies from, line ${i + 1}`} type="date" value={l.rateFrom} onChange={(ev) => setLine(i, { rateFrom: ev.target.value })} error={e("rate_valid_from") ?? e("gst_rate")} />
                  )}
                </>
              )}
              {/* In the grid's last cell, so removing a line adds no row below the form. */}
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
            </fieldset>
            ),
          };
        })}
        />
        </div>
        </section>
      </fieldset>

      {err && <Banner tone="error">{errorText(err)}</Banner>}
      {discard.error && <Banner tone="error">{errorText(discard.error)}</Banner>}
      {!decided && mayEdit && (
        <div className="savebar">
          <Button type="submit" busy={confirm.isPending}>
            {stock ? "Confirm and add to my products" : "Confirm this bill"}
          </Button>
          {/* Which section the bill is confirmed under (D-129, D-226), beside the button it changes. A select, not three
              side-by-side choices, so the save bar stays one row and the form keeps to one laptop screen. */}
          <select aria-label="This bill is for" value={purpose} onChange={(e) => onPurpose(e.target.value as Purpose)}>
            {PURPOSES.map((p) => (
              <option key={p} value={p}>
                {PURPOSE_NAME[p]}
              </option>
            ))}
          </select>
          <label className="check">
            <input type="checkbox" checked={reverseCharge} onChange={(e) => setReverseCharge(e.target.checked)} /> Reverse charge
          </label>
          <Button type="button" variant="secondary" busy={discard.isPending} onClick={() => discard.mutate(undefined, { onSuccess: () => { leaving.current = true; navigate(`/b/${businessId}/purchases`); } })}>
            Set this invoice aside
          </Button>
        </div>
      )}
      {leaveQuestion}
    </form>
  );
}
