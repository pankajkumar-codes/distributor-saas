import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";

import { errorText } from "../../api/errors";
import { formatDate } from "../../format/dates";
import { formatRupees, formatSigned } from "../../format/money";
import { Banner } from "../../kit/Banner";
import { InvoicingLink, InvoicingOffNotice, useInvoicingOff } from "../../kit/Invoicing";
import { Button } from "../../kit/Button";
import { useSingleFlight } from "../../kit/singleFlight";
import { useSupportView } from "../../kit/SupportView";
import { PaymentsPanel } from "../payments/PaymentsPanel";
import { usePaymentSettings } from "../payments/usePayments";
import { pdfFile, pdfFileName } from "./share";
import { ShareDialog } from "./ShareDialog";
import { useCreditState } from "./useCredit";
import { downloadDocumentPdf, useDocumentPdfRequest, type DocumentDetail } from "./useFinalize";

const CANCEL_REASON: Record<string, string> = {
  raised_in_error: "raised by mistake",
  duplicate: "a duplicate of another invoice",
  did_not_happen: "the sale did not happen",
};
const nonzero = (amount: string) => /[1-9]/.test(amount);
const lines = (parts: string[]) => (parts.length ? parts.join(", ") : "—");

const Kv = ({ k, children, total }: { k: ReactNode; children: ReactNode; total?: boolean }) => (
  <div className={total ? "kv total" : "kv"}>
    <span>{k}</span>
    <span className="num">{children}</span>
  </div>
);

/**
 * A finalized invoice in the Ledger look (mocks v16, R.doc): the number in the heading, Parties on the left, Items and
 * Totals on the right, and the PDF as the one primary button. While live numbering is off every invoice is a practice
 * one, and says so here and on the PDF. Every figure is the server's string and the PDF state is the server's; nothing
 * is worked out in the page. The button downloads the file (#422): a signed link lasts a minute, so the page never shows
 * one it read earlier; it reads a fresh one on each press, and offers it as a link only right after a download started.
 * Send to customer (#614, #793) shares the PDF from a phone's share menu, or downloads it the same way and opens WhatsApp or
 * the mail app; it is not offered on practice or cancelled documents, which are not for customers.
 */
export function FinalizedPanel({ businessId, businessName = "", doc, mayAdjust = true, payments }: {
  businessId: string;
  businessName?: string;
  doc: DocumentDetail;
  mayAdjust?: boolean;
  payments?: { business: string; mayRecord: boolean }; // #599: set only while payments are switched on
}) {
  const queryClient = useQueryClient();
  const support = useSupportView() !== undefined; // reads the invoice, never its file
  const off = useInvoicingOff(businessId); // #814: Adjust and New invoice stay, greyed out
  const ask = useDocumentPdfRequest(businessId, doc.id, () => undefined); // the download reads the document itself
  const once = useSingleFlight();
  const [busy, setBusy] = useState(false);
  const [started, setStarted] = useState<string | null>(null); // the link the last press downloaded from
  const [sharing, setSharing] = useState(false);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  const s = doc.pdf.status;
  const isDebit = doc.kind === "debit_note";
  const isNote = doc.kind === "credit_note" || isDebit;
  const credit = useCreditState(businessId, doc.id, !isNote); // an invoice lists the notes made against it (#456)
  const what = isDebit ? "debit note" : isNote ? "credit note" : "invoice";
  const cancelled = doc.cancel_reason != null;
  const mayShare = !doc.is_practice && !cancelled;
  const upiId = usePaymentSettings(businessId, Boolean(payments) && mayShare && !isNote).data?.upi_id; // #599: only while payments are on
  const working = busy || ask.isPending;
  const download = () =>
    new Promise<boolean>((settled) =>
      once((done) => {
        setBusy(true);
        setStarted(null);
        downloadDocumentPdf(queryClient, businessId, doc.id, () => ask.mutateAsync(), () => alive.current)
          .then((url) => {
            if (alive.current) setStarted(url);
            settled(url !== null);
          })
          .catch(() => settled(false)) // the request's error is shown from `ask`, a failed read from the page's own query
          .finally(() => {
            if (alive.current) setBusy(false);
            done();
          });
      }),
    );
  // #793: the same PDF read into the page for a phone's share menu, so nothing is saved to the device.
  const getFile = async () => {
    let name = pdfFileName(doc.doc_number);
    const url = await downloadDocumentPdf(queryClient, businessId, doc.id, () => ask.mutateAsync(), () => alive.current, (_, given) => {
      name = given ?? name;
    });
    if (!url) throw new Error("no PDF");
    return pdfFile(url, name);
  };
  return (
    <>
      <p className="eyebrow">
        <Link to={`/b/${businessId}/documents`}>Sell / Issued invoices</Link> / <span className="num">{doc.doc_number}</span>
      </p>
      <div className="between docact">
        <h1>
          {isDebit ? "Debit note issued" : isNote ? "Credit note issued" : cancelled ? "Invoice cancelled" : "Invoice issued"} <span className="muted num">{doc.doc_number}</span>
        </h1>
        <div className="row">
          <Link to={`/b/${businessId}/documents`}>Issued invoices</Link>
          {!mayAdjust ? null : isNote || cancelled ? (
            <InvoicingLink businessId={businessId} className="btn btn-secondary" to={`/b/${businessId}/invoices/new`}>
              New invoice
            </InvoicingLink>
          ) : (
            <InvoicingLink businessId={businessId} className="btn btn-secondary" to={`/b/${businessId}/documents/${doc.id}/adjust`} doing="adjust an invoice">
              Adjust invoice
            </InvoicingLink>
          )}
          {mayShare && !support && (
            <Button type="button" variant="secondary" disabled={working} onClick={() => setSharing(true)}>
              Send to customer
            </Button>
          )}
          {!support && (
            <Button type="button" variant="primary" busy={working} onClick={download}>
              {doc.is_practice ? "Download practice PDF" : "Download PDF"}
            </Button>
          )}
        </div>
      </div>
      {mayAdjust && off && <InvoicingOffNotice businessId={businessId} doing="adjust this invoice or create new ones" />}
      {sharing && (
        <ShareDialog
          doc={{ kind: doc.kind, doc_number: doc.doc_number, doc_date: doc.doc_date, doc_total: doc.doc_total, buyer: doc.buyer?.name ?? doc.counterparty_name, business: businessName }}
          upiId={upiId}
          onDownload={download}
          getFile={getFile}
          onClose={() => setSharing(false)}
        />
      )}
      {ask.error && <Banner tone="error">{errorText(ask.error)}</Banner>}
      {s === "failed" && <Banner tone="error">We couldn't make the PDF. Try again. Your {what} is saved.</Banner>}
      {working && (s === "queued" || s === "rendering") && (
        <p className="hint" role="status">
          Making the PDF. It downloads by itself when it is ready.
        </p>
      )}
      {started && !working && (
        <p className="hint" role="status">
          Your PDF is downloading. If it didn't start,{" "}
          <a href={started} target="_blank" rel="noopener noreferrer">
            open the PDF
          </a>{" "}
          (this link works for a minute; press Download again for a new one).
        </p>
      )}
      {cancelled && (
        <Banner tone="error">
          <strong>Cancelled</strong> ({CANCEL_REASON[doc.cancel_reason ?? ""] ?? doc.cancel_reason}). The number stays used and the invoice stays in your records; it is
          counted as cancelled in GSTR-1 Table 13 and its goods went back to stock.
        </Banner>
      )}
      {doc.is_practice && isNote ? (
        <Banner tone="warn">
          <strong>Practice {what}.</strong> Not for customers and never in GST filing. Issued, locked · {formatDate(doc.doc_date)}
        </Banner>
      ) : doc.is_practice ? (
        <Banner tone="warn">
          <strong>Practice invoice.</strong> Not for customers: it is not a tax invoice and is not in any GST return. Live invoice numbers start when the owner turns on
          live numbering in Settings, Invoice numbering. Issued, locked · {formatDate(doc.doc_date)}
        </Banner>
      ) : (
        <p className="hint">Issued, locked · {formatDate(doc.doc_date)}</p>
      )}
      <div className="grid2 docgrid">
        {/* #444: Items sit under Parties on the left; Totals on the right */}
        <div>
          <section className="panel" aria-labelledby="parties">
            <div className="panel-h">
              <h2 id="parties">Parties</h2>
            </div>
            <div className="pad">
              {isNote && doc.original && (
                <>
                  <div className="kv">
                    <span>Against invoice</span>
                    <span className="r">
                      {doc.original_document_id ? (
                        <Link className="num" to={`/b/${businessId}/documents/${doc.original_document_id}`}>
                          {doc.original.number}
                        </Link>
                      ) : (
                        <span className="num">{doc.original.number}</span>
                      )}{" "}
                      <span className="sub2">dated {formatDate(doc.original.date)}</span>
                    </span>
                  </div>
                  <Kv k="Reason">{doc.reason ?? "—"}</Kv>
                  {doc.stock_treatment && (
                    <Kv k="Returned goods">{doc.stock_treatment === "restock" ? "Back to stock" : "Returned and written off"}</Kv>
                  )}
                </>
              )}
              <div className="kv">
                <span>Buyer</span>
                <span className="r">
                  <b>{doc.buyer?.name ?? doc.counterparty_name ?? "Cash sale"}</b>
                  {doc.buyer?.gstin && (
                    <>
                      <br />
                      <span className="num sub2">GSTIN {doc.buyer.gstin}</span>
                    </>
                  )}
                  {doc.buyer && doc.buyer.address.length > 0 && (
                    <>
                      <br />
                      <span className="sub2">{lines(doc.buyer.address)}</span>
                    </>
                  )}
                </span>
              </div>
              {doc.ship_to && (
                <div className="kv">
                  <span>Ship to</span>
                  <span className="r">{[...doc.ship_to.address, doc.ship_to.state].filter(Boolean).join(", ") || "—"}</span>
                </div>
              )}
              <div className="kv">
                <span>Place of supply</span>
                <span className="r">
                  <b>{doc.place_of_supply ?? "—"}</b> · {doc.is_inter_state ? "Inter-state (IGST)" : "Within the state (CGST + SGST)"}
                  <br />
                  <span className="sub2 why">{posBasisText(doc.pos_basis, doc.pos_override_reason)}</span>
                </span>
              </div>
              <Kv k="Seller GSTIN">{doc.gstin}</Kv>
              {/* #716: with the Payments panel on the right the due date is there, so the issued page fits a laptop */}
              {doc.due_date && !(payments && !isNote) && <Kv k="Due date">{formatDate(doc.due_date)}</Kv>}
            </div>
          </section>
          <section className="panel" aria-labelledby="items">
            <div className="panel-h">
              <h2 id="items">Items</h2>
            </div>
            <div className="tablewrap">
              <table className="products">
                <thead>
                  <tr>
                    <th scope="col">Item</th>
                    <th scope="col" className="r">Qty</th>
                    <th scope="col" className="r">Rate</th>
                    <th scope="col" className="r">Taxable</th>
                    <th scope="col" className="r">Tax</th>
                    <th scope="col" className="r">Amount</th>
                  </tr>
                </thead>
                <tbody>
                  {doc.lines.map((l) => (
                    <tr key={l.no}>
                      <td data-label="Item">
                        {l.description}
                        <div className="sub2 num">HSN {l.hsn}</div>
                      </td>
                      <td data-label="Qty" className="r num">
                        {l.quantity} {l.uqc ?? ""}
                      </td>
                      <td data-label="Rate" className="r num">{l.unit_price ? formatRupees(l.unit_price) : "—"}</td>
                      <td data-label="Taxable" className="r num">
                        {formatRupees(l.taxable)}
                        {l.discount && <div className="sub2">Discount {formatRupees(l.discount)}</div>}
                      </td>
                      <td data-label="Tax" className="r num">
                        {l.taxes.length === 0 ? "—" : l.taxes.map((t) => <span key={t.component} className="taxpart">{t.component} {t.rate}% {formatRupees(t.amount)}</span>)}
                      </td>
                      <td data-label="Amount" className="r num">{formatRupees(l.total)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </div>
        <div>
          <section className="panel" aria-labelledby="totals">
            <div className="panel-h">
              <h2 id="totals">Totals</h2>
            </div>
            <div className="pad">
              {nonzero(doc.line_discount_total) && <Kv k="Line discounts">{formatRupees(doc.line_discount_total)}</Kv>}
              {nonzero(doc.invoice_discount) && <Kv k="Invoice discount">{formatRupees(doc.invoice_discount)}</Kv>}
              {nonzero(doc.charges_total) && <Kv k={doc.charges_label ?? "Charges"}>{formatRupees(doc.charges_total)}</Kv>}
              <Kv k="Taxable value">{formatRupees(doc.taxable_total)}</Kv>
              {doc.is_inter_state ? (
                <Kv k="IGST">{formatRupees(doc.igst_total)}</Kv>
              ) : (
                <>
                  <Kv k="CGST">{formatRupees(doc.cgst_total)}</Kv>
                  <Kv k={doc.utgst ? "UTGST" : "SGST"}>{formatRupees(doc.sgst_total)}</Kv>
                </>
              )}
              {nonzero(doc.cess_total) && <Kv k="Cess">{formatRupees(doc.cess_total)}</Kv>}
              {nonzero(doc.round_off) && <Kv k="Round off">{formatSigned(doc.round_off)}</Kv>}
              <Kv k={isDebit ? "Added" : isNote ? "Credited" : "Total"} total>
                {formatRupees(doc.doc_total)}
              </Kv>
              <p className="hint words">{doc.amount_in_words}</p>
            </div>
          </section>
          {!isNote && payments && (
            <PaymentsPanel businessId={businessId} documentId={doc.id} business={payments.business} buyer={doc.buyer?.name ?? doc.counterparty_name} mayRecord={payments.mayRecord} />
          )}
          {!isNote && credit.data && credit.data.notes.length > 0 && (
            <section className="panel" aria-labelledby="notes">
              <div className="panel-h">
                <h2 id="notes">Credit and debit notes</h2>
              </div>
              <div className="pad">
                {credit.data.notes.map((n) => (
                  <div className="kv" key={n.id}>
                    <span>
                      <Link className="num" to={`/b/${businessId}/documents/${n.id}`}>
                        {n.doc_number}
                      </Link>{" "}
                      <span className="sub2">
                        {n.kind === "debit_note" ? "Debit note" : "Credit note"} · {formatDate(n.doc_date)}
                      </span>
                    </span>
                    <span className="num">
                      {n.kind === "debit_note" ? "+" : "−"}
                      {formatRupees(n.doc_total)}
                    </span>
                  </div>
                ))}
                <Kv k="Still on the invoice" total>
                  {formatRupees(credit.data.remaining_total)}
                </Kv>
              </div>
            </section>
          )}
        </div>
      </div>
    </>
  );
}

/** Why the place of supply is what it is, in the words of the box that was set on the draft. States what the app did; no rule of its own. */
function posBasisText(basis: DocumentDetail["pos_basis"], reason: string | null): string {
  switch (basis) {
    case "override":
      return `Chosen by hand on the draft. Reason given: ${reason ?? "—"}`;
    case "third_party":
      return "The buyer's GSTIN state: the goods went to another person on the buyer's direction (\"Goods go to a third party, not the buyer\" was ticked).";
    case "customer_collects":
      return "The buyer's GSTIN state: the buyer collects the goods (\"The customer collects the goods\" was ticked).";
    case "buyer_address":
      return "The buyer has no GSTIN: their delivery address, or billing address if none.";
    default:
      return "Where the goods are delivered.";
  }
}
