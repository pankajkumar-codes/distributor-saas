import { useState } from "react";

import { errorText } from "../../api/errors";
import { formatDate } from "../../format/dates";
import { formatRupees } from "../../format/money";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { RecordPaymentDialog, RemovePaymentDialog } from "./RecordPaymentDialog";
import { ReminderDialog } from "./ReminderDialog";
import { STATUS_CHIP, useInvoicePayments, usePaymentSettings, type Payment } from "./usePayments";

const nonzero = (amount: string) => /[1-9]/.test(amount);

/**
 * The Payments panel under Totals on an issued invoice (mocks v1 A). Shown only while payments are switched on. The
 * figures are the server's; owner, admin and billing see Record payment, Remove and Send reminder; the CA reads.
 */
export function PaymentsPanel({ businessId, documentId, business, buyer, mayRecord }: {
  businessId: string;
  documentId: string;
  business: string;
  buyer: string | null;
  mayRecord: boolean;
}) {
  const money = useInvoicePayments(businessId, documentId, true);
  const upiId = usePaymentSettings(businessId).data?.upi_id;
  const [open, setOpen] = useState<"record" | "remind" | null>(null);
  const [removing, setRemoving] = useState<Payment | null>(null);
  const m = money.data;
  if (money.error) return <Banner tone="error">{errorText(money.error)}</Banner>;
  if (!m) return null;
  const overdue = m.overdue_days > 0;
  const chip = overdue ? { label: `Overdue ${m.overdue_days} day${m.overdue_days === 1 ? "" : "s"}`, tone: "chip-bad" } : STATUS_CHIP[m.status];
  const due = nonzero(m.balance) && !m.balance.startsWith("-");
  return (
    <section className="panel" aria-labelledby="payments">
      <div className="panel-h">
        <h2 id="payments">Payments</h2>
        <span className={`chip ${chip.tone}`}>{chip.label}</span>
      </div>
      <div className="pad">
        {m.status === "cancelled" ? (
          <p className="hint">Cancelled: nothing is due on this invoice.</p>
        ) : (
          <>
            {/* #716: the invoice total is in Totals just above, so it is repeated only as the base for notes; with
                nothing received the Received row is left out too, so the issued page still fits a laptop screen */}
            {(nonzero(m.debited) || nonzero(m.credited)) && (
              <div className="kv">
                <span>Invoice total</span>
                <span className="num">{formatRupees(m.total)}</span>
              </div>
            )}
            {nonzero(m.debited) && (
              <div className="kv">
                <span>Debit notes</span>
                <span className="num">+{formatRupees(m.debited)}</span>
              </div>
            )}
            {nonzero(m.credited) && (
              <div className="kv">
                <span>Credit notes</span>
                <span className="num">−{formatRupees(m.credited)}</span>
              </div>
            )}
            {nonzero(m.received) && (
              <div className="kv">
                <span>Received</span>
                <span className="num">−{formatRupees(m.received)}</span>
              </div>
            )}
            <div className="kv total">
              <span>{m.status === "overpaid" ? "Received more than due" : "Balance due"}</span>
              <span className="num">{formatRupees(m.balance.replace(/^-/, ""))}</span>
            </div>
            {due && (
              <p className="hint">
                Due {formatDate(m.due_on)} · {overdue ? `${m.overdue_days} day${m.overdue_days === 1 ? "" : "s"} late` : "not yet due"}
              </p>
            )}
          </>
        )}
        {m.payments.length > 0 && (
          <ul className="paylist" aria-label="Payments received">
            {m.payments.map((p) => (
              <li key={p.id} className={p.removed ? "removed" : undefined}>
                <span>
                  {p.removed ? <s className="num">{formatDate(p.received_on)}</s> : <span className="num">{formatDate(p.received_on)}</span>}
                  <span className="sub2">
                    {" "}
                    · {p.mode_label}
                    {p.reference ? ` · ${p.reference}` : ""}
                    {p.note ? ` · ${p.note}` : ""}
                    {p.removed && ` · removed: "${p.removed_reason ?? ""}"`}
                  </span>
                </span>
                <span className="num r">
                  {p.removed ? <s>{formatRupees(p.amount)}</s> : formatRupees(p.amount)}
                  {mayRecord && !p.removed && (
                    <>
                      {" "}
                      <Button type="button" variant="link" className="sub2" onClick={() => setRemoving(p)}>
                        Remove
                      </Button>
                    </>
                  )}
                </span>
              </li>
            ))}
          </ul>
        )}
        {mayRecord && due && (
          <div className="row">
            <Button type="button" onClick={() => setOpen("record")}>
              Record payment
            </Button>
            <Button type="button" variant="secondary" onClick={() => setOpen("remind")}>
              Send reminder
            </Button>
          </div>
        )}
      </div>
      {open === "record" && (
        <RecordPaymentDialog businessId={businessId} documentId={documentId} number={m.doc_number} balance={m.balance} invoiceDate={m.doc_date} onClose={() => setOpen(null)} />
      )}
      {open === "remind" && (
        <ReminderDialog
          customer={buyer}
          business={business}
          invoices={[{ doc_number: m.doc_number, doc_date: m.doc_date, due_on: m.due_on, balance: m.balance, overdue_days: m.overdue_days }]}
          owed={m.balance}
          upiId={upiId}
          onClose={() => setOpen(null)}
        />
      )}
      {removing && <RemovePaymentDialog businessId={businessId} documentId={documentId} payment={removing} onClose={() => setRemoving(null)} />}
    </section>
  );
}
