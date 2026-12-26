import { useState } from "react";

import { errorText, type ApiError } from "../../api/errors";
import { formatDate, todayIst } from "../../format/dates";
import { formatRupees } from "../../format/money";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { Field } from "../../kit/Field";
import { useFormKey } from "../../kit/formKey";
import { useSingleFlight } from "../../kit/singleFlight";
import { Dialog } from "../../kit/Dialog";
import { useRecordPayment, useRemovePayment, type Payment, type PaymentIn } from "./usePayments";
import { TEXT_MAX } from "../../kit/limits";

const MODES: { value: PaymentIn["mode"]; label: string }[] = [
  { value: "cash", label: "Cash" },
  { value: "upi", label: "UPI" },
  { value: "bank_transfer", label: "Bank transfer" },
  { value: "cheque", label: "Cheque" },
  { value: "card", label: "Card" },
  { value: "other", label: "Other" },
];
const fieldError = (e: ApiError | null, field: string) => (e && e.field === field ? (e.fix ? `${e.message}. ${e.fix}.` : e.message) : undefined);

/** Record payment (mocks v1 B). The amount starts at the balance due; the server refuses more than that. */
export function RecordPaymentDialog({ businessId, documentId, number, balance, invoiceDate, onClose }: {
  businessId: string;
  documentId: string;
  number: string;
  balance: string;
  invoiceDate: string;
  onClose: () => void;
}) {
  const key = useFormKey(`payment:${documentId}`);
  const once = useSingleFlight();
  const [amount, setAmount] = useState(balance);
  const [on, setOn] = useState(todayIst());
  const [mode, setMode] = useState<PaymentIn["mode"]>("upi");
  const [reference, setReference] = useState("");
  const [note, setNote] = useState("");
  const record = useRecordPayment(
    businessId,
    documentId,
    key.current,
    () => {
      key.reset();
      onClose();
    },
    key.reset,
  );
  const e = record.error;
  const save = () =>
    once((done) => {
      record
        .mutateAsync({ amount: amount.trim(), received_on: on, mode, reference: reference.trim() || null, note: note.trim() || null })
        .catch(() => undefined)
        .finally(done);
    });
  return (
    <Dialog
      title={`Record payment for ${number}`}
      sub={<>Balance due <span className="num">{formatRupees(balance)}</span></>}
      onClose={onClose}
      footer={
        <>
          <Button type="button" variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="button" busy={record.isPending} onClick={save}>
            Save payment
          </Button>
        </>
      }
    >
      <Field maxLength={TEXT_MAX.amount}
        label="Amount received (₹)"
        inputMode="decimal"
        className="num"
        value={amount}
        onChange={(ev) => setAmount(ev.target.value)}
        hint={`Up to ${formatRupees(balance)}, the balance due.`}
        error={fieldError(e, "amount")}
      />
      <Field
        label="Date received"
        type="date"
        value={on}
        min={invoiceDate}
        max={todayIst()}
        onChange={(ev) => setOn(ev.target.value)}
        hint={`Not in the future, not before the invoice date (${formatDate(invoiceDate)}).`}
        error={fieldError(e, "received_on")}
      />
      <fieldset className="field">
        <legend>How was it paid?</legend>
        <div className="seg">
          {MODES.map((m) => (
            <label key={m.value} className={mode === m.value ? "seg-opt on" : "seg-opt"}>
              <input type="radio" name="payment-mode" value={m.value} checked={mode === m.value} onChange={() => setMode(m.value)} /> {m.label}
            </label>
          ))}
        </div>
      </fieldset>
      <Field label="Reference (optional)" maxLength={60} placeholder="UTR, cheque number" value={reference} onChange={(ev) => setReference(ev.target.value)} error={fieldError(e, "reference")} />
      <Field label="Note (optional)" maxLength={300} value={note} onChange={(ev) => setNote(ev.target.value)} error={fieldError(e, "note")} />
      {e && !e.field && <Banner tone="error">{e.fix ? `${e.message}. ${e.fix}.` : errorText(e)}</Banner>}
    </Dialog>
  );
}

/** Remove a payment recorded by mistake (mocks v1 B): a reason is required; the payment stays listed, marked removed. */
export function RemovePaymentDialog({ businessId, documentId, payment, onClose }: { businessId: string; documentId: string; payment: Payment; onClose: () => void }) {
  const key = useFormKey(`remove-payment:${payment.id}`);
  const once = useSingleFlight();
  const [reason, setReason] = useState("");
  const remove = useRemovePayment(
    businessId,
    documentId,
    key.current,
    () => {
      key.reset();
      onClose();
    },
    key.reset,
  );
  const e = remove.error;
  const go = () =>
    once((done) => {
      remove
        .mutateAsync({ paymentId: payment.id, reason: reason.trim() })
        .catch(() => undefined)
        .finally(done);
    });
  return (
    <Dialog
      title="Remove this payment?"
      sub={<><span className="num">{formatRupees(payment.amount)}</span> · {payment.mode_label} · {formatDate(payment.received_on)}</>}
      onClose={onClose}
      footer={
        <>
          <Button type="button" variant="secondary" onClick={onClose}>
            Keep it
          </Button>
          <Button type="button" variant="danger" busy={remove.isPending} disabled={!reason.trim()} onClick={go}>
            Remove payment
          </Button>
        </>
      }
    >
      <Field
        label="Why are you removing it?"
        maxLength={300}
        value={reason}
        onChange={(ev) => setReason(ev.target.value)}
        hint="It stays in the record, marked removed, and the balance goes back up."
        error={fieldError(e, "reason")}
      />
      {e && !e.field && <Banner tone="error">{errorText(e)}</Banner>}
    </Dialog>
  );
}
