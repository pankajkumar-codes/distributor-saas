import { useState } from "react";
import { useParams } from "react-router-dom";

import { errorText, type ApiError } from "../../api/errors";
import { canUpload, canViewPurchases } from "../../auth/roles";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { Field } from "../../kit/Field";
import { Loading } from "../../kit/Loading";
import { PreviewButton } from "../preview/PreviewButton";
import { NoAccess } from "../../kit/NoAccess";
import { NotFound } from "../../kit/NotFound";
import { PageHead } from "../../kit/PageHead";
import { TopBar } from "../../kit/TopBar";
import { formatDate } from "../../format/dates";
import { formatRupees } from "../../format/money";
import { PURPOSE_NAME, useAddPurchaseNote, usePurchaseInvoice, usePurchaseNotes, type Purpose, type PurchaseNoteIn } from "./usePurchases";
import { TEXT_MAX } from "../../kit/limits";

type Kind = PurchaseNoteIn["kind"];
const KIND_NAME: Record<Kind, string> = { credit: "Credit note", debit: "Debit note" };
const AMOUNTS = [
  ["taxable_value", "Taxable value"],
  ["igst", "IGST"],
  ["cgst", "CGST"],
  ["sgst", "SGST/UTGST"],
  ["cess", "Cess"],
] as const;
type Amounts = Record<(typeof AMOUNTS)[number][0], string>;
const blank = (): { kind: Kind; number: string; date: string; amounts: Amounts } => ({
  kind: "credit",
  number: "",
  date: "",
  amounts: { taxable_value: "", igst: "", cgst: "", sgst: "", cess: "" },
});

/** The body the server records: exactly what was typed. A blank amount is zero. */
export function noteBody(form: ReturnType<typeof blank>): PurchaseNoteIn {
  const amount = (name: keyof Amounts) => form.amounts[name].trim() || "0";
  return {
    kind: form.kind,
    note_number: form.number.trim(),
    note_date: form.date,
    taxable_value: amount("taxable_value"),
    igst: amount("igst"),
    cgst: amount("cgst"),
    sgst: amount("sgst"),
    cess: amount("cess"),
  };
}

/**
 * One confirmed purchase bill and the supplier's credit and debit notes against it (#551). A credit note takes its tax
 * off the GSTR-3B 4(A)(5) total in the month of its date, and a debit note adds to it. A note never changes stock.
 */
export function PurchaseInvoicePage() {
  const { businessId = "", reviewId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const bill = usePurchaseInvoice(businessId, reviewId);
  const notes = usePurchaseNotes(businessId, reviewId);
  const add = useAddPurchaseNote(businessId, reviewId);
  const [form, setForm] = useState(blank);
  const [saved, setSaved] = useState<string | null>(null);

  if (businesses.isPending) return <main className="page" aria-busy="true"><Loading /></main>;
  if (!business) return <NotFound />;
  if (!canViewPurchases(business)) return <NoAccess businessId={businessId} />;
  if (bill.error?.status === 404) return <NotFound />;
  const mayAdd = canUpload(business.role);
  const err = add.error as ApiError | null;
  const fieldError = (field: string) => (err?.field === field ? err.message : undefined);
  const b = bill.data;
  const purpose = (b?.purpose ?? "resale") as Purpose;
  const amountField = ([name, label]: (typeof AMOUNTS)[number]) => (
    <Field maxLength={TEXT_MAX.amount}
      key={name}
      label={label}
      inputMode="decimal"
      value={form.amounts[name]}
      onChange={(e) => setForm({ ...form, amounts: { ...form.amounts, [name]: e.target.value } })}
      error={fieldError(name)}
    />
  );

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page page-wide">
        <PageHead
          crumbs={[{ label: "Sell" }, { label: "Purchase invoices", to: `/b/${businessId}/purchases${purpose === "business_use" ? "?section=business_use" : ""}` }, { label: PURPOSE_NAME[purpose] }, { label: b ? b.doc_number : "Invoice" }]}
          title={b ? `Invoice ${b.doc_number}` : "Purchase invoice"}
          sub="Add a credit or debit note your supplier sent against this bill. It changes the input tax on your GSTR-3B worksheet in the month of the note. It never changes your stock: goods you sent back are adjusted on the Stock page."
        >
          {b && <PreviewButton businessId={businessId} source={{ of: "purchase-invoice", id: reviewId }} name={`Bill ${b.doc_number}`} className="" />}
        </PageHead>
        {bill.isPending && <Loading query={bill} />}
        {bill.error && <Banner tone="error">{errorText(bill.error)}</Banner>}
        {b && (
          <section className="panel pad" aria-label="The bill">
            <dl className="factrow">
              <div><dt>Supplier</dt><dd>{b.supplier_name ?? <span className="num">{b.supplier_gstin}</span>}</dd></div>
              <div><dt>Bill date</dt><dd className="num">{formatDate(b.doc_date)}</dd></div>
              {b.received_on && <div><dt>Goods received</dt><dd className="num">{formatDate(b.received_on)}</dd></div>}
              <div><dt>Lines</dt><dd>{b.line_count}</dd></div>
              <div><dt>Tax on the bill</dt><dd className="num">{formatRupees(b.tax_total ?? "0")}</dd></div>
              {b.reverse_charge && <div><dt>Reverse charge</dt><dd>Yes</dd></div>}
            </dl>
          </section>
        )}

        <div className="cols2">
          <section className="panel" aria-labelledby="notes-h">
            <div className="panel-h">
              <h2 id="notes-h">Notes from the supplier</h2>
            </div>
            {notes.isPending && <Loading query={notes} />}
            {notes.error && <Banner tone="error">{errorText(notes.error)}</Banner>}
            {notes.data?.length === 0 && <p className="empty">No credit or debit notes on this bill.</p>}
            {!!notes.data?.length && (
              <div className="scrollpanel short" tabIndex={0} role="region" aria-label="Notes on this bill">
                <table className="rowcards ltable">
                  <thead>
                    <tr>
                      <th scope="col">Note</th>
                      <th scope="col">Date</th>
                      <th scope="col" className="r">Tax</th>
                    </tr>
                  </thead>
                  <tbody>
                    {notes.data.map((n) => (
                        <tr key={n.id}>
                          <td data-label="Note">
                            <span className="num">{n.note_number}</span>
                            <div className="sub2">{KIND_NAME[n.kind]}</div>
                          </td>
                          <td data-label="Date" className="num">{formatDate(n.note_date)}</td>
                          <td data-label="Tax" className="r num">
                            {n.kind === "credit" ? "−" : "+"}
                            {formatRupees(n.tax_total)}
                          </td>
                        </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {mayAdd && (
            <section className="panel" aria-labelledby="add-h">
              <div className="panel-h">
                <h2 id="add-h">Add a note</h2>
              </div>
              <form
                className="pad"
                onSubmit={(e) => {
                  e.preventDefault();
                  setSaved(null);
                  add.mutate(noteBody(form), {
                    onSuccess: (n) => {
                      setSaved(`${KIND_NAME[n.kind]} ${n.note_number} added.`);
                      setForm(blank());
                    },
                  });
                }}
              >
                <fieldset className="seg2-field">
                  <legend className="visually-hidden">The supplier sent</legend>
                  <div className="seg2">
                    {(["credit", "debit"] as const).map((k) => (
                      <label key={k}>
                        <input type="radio" name="kind" value={k} checked={form.kind === k} onChange={() => setForm({ ...form, kind: k })} />
                        <span>{KIND_NAME[k]}</span>
                      </label>
                    ))}
                  </div>
                </fieldset>
                <div className="f2">
                  <Field maxLength={TEXT_MAX.docNumber} label="Note number" value={form.number} onChange={(e) => setForm({ ...form, number: e.target.value })} error={fieldError("note_number")} />
                  <Field label="Note date" type="date" value={form.date} onChange={(e) => setForm({ ...form, date: e.target.value })} error={fieldError("note_date")} />
                </div>
                {/* Inputs line up at the bottom even where a label wraps onto two lines. */}
                <div className="f5" style={{ alignItems: "end" }}>{AMOUNTS.map(amountField)}</div>
                {err && !AMOUNTS.some(([n]) => n === err.field) && err.field !== "note_number" && err.field !== "note_date" && <Banner tone="error">{errorText(err)}</Banner>}
                {saved && <Banner>{saved}</Banner>}
                <Button type="submit" busy={add.isPending}>
                  Add the {form.kind === "credit" ? "credit" : "debit"} note
                </Button>
              </form>
            </section>
          )}
        </div>
      </main>
    </>
  );
}
