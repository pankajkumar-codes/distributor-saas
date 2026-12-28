import { useState } from "react";

import { errorText, type ApiError } from "../../api/errors";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { Field } from "../../kit/Field";
import { TEXT_MAX } from "../../kit/limits";
import { PURPOSE_NAME, type NoteWithoutBillIn, type Purpose } from "./usePurchases";

type Kind = NoteWithoutBillIn["kind"];
export const KIND_NAME: Record<Kind, string> = { credit: "Credit note", debit: "Debit note" };
const AMOUNTS = [
  ["taxable_value", "Taxable value"],
  ["igst", "IGST"],
  ["cgst", "CGST"],
  ["sgst", "SGST/UTGST"],
  ["cess", "Cess"],
] as const;
type AmountName = (typeof AMOUNTS)[number][0];
const HEAD_FIELDS = ["supplier_gstin", "supplier_name", "note_number", "note_date", "original_number", "original_date"]; // shown under their fields

export type NoteValues = {
  kind: Kind;
  gstin: string;
  name: string;
  number: string;
  date: string;
  original: string;
  originalDate: string;
  purpose: Purpose;
  reverseCharge: boolean;
  amounts: Record<AmountName, string>;
};

export const blankNote = (over: Partial<NoteValues> = {}): NoteValues => ({
  kind: "credit",
  gstin: "",
  name: "",
  number: "",
  date: "",
  original: "",
  originalDate: "",
  purpose: "business_use",
  reverseCharge: false,
  amounts: { taxable_value: "", igst: "", cgst: "", sgst: "", cess: "" },
  ...over,
});

/** The body the server records: exactly what was typed. A blank amount is zero; a blank optional field is left out. */
export function noteWithoutBillBody(v: NoteValues): NoteWithoutBillIn {
  const amount = (name: AmountName) => v.amounts[name].trim() || "0";
  return {
    kind: v.kind,
    supplier_gstin: v.gstin.trim(),
    supplier_name: v.name.trim() || null,
    note_number: v.number.trim(),
    note_date: v.date,
    original_number: v.original.trim() || null,
    original_date: v.originalDate || null,
    purpose: v.purpose,
    reverse_charge: v.reverseCharge,
    taxable_value: amount("taxable_value"),
    igst: amount("igst"),
    cgst: amount("cgst"),
    sgst: amount("sgst"),
    cess: amount("cess"),
  };
}

/**
 * A supplier's credit or debit note whose bill isn't in Kartaa (#890): Amazon's fee credit notes name no invoice, and a
 * bill may be from before you used Kartaa. If the original invoice it names is one bill here, the server puts it on that
 * bill. Used on Supplier notes and on the check screen of an uploaded note file.
 */
export function NoteForm({
  initial,
  pending,
  error,
  disabled,
  onSubmit,
  submitLabel,
}: {
  initial: NoteValues;
  pending: boolean;
  error: ApiError | null;
  disabled?: boolean;
  onSubmit: (v: NoteValues, reset: () => void) => void;
  submitLabel?: (v: NoteValues) => string;
}) {
  const [v, setV] = useState(initial);
  const fieldError = (field: string) => (error?.field === field ? error.message : undefined);
  const onAmount = AMOUNTS.some(([n]) => n === error?.field);
  return (
    <form
      className="pad"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit(v, () => setV(blankNote({ purpose: v.purpose })));
      }}
    >
      <fieldset disabled={disabled} className="plain">
        <fieldset className="seg2-field">
          <legend className="visually-hidden">The supplier sent</legend>
          <div className="seg2">
            {(["credit", "debit"] as const).map((k) => (
              <label key={k}>
                <input type="radio" name="note-kind" value={k} checked={v.kind === k} onChange={() => setV({ ...v, kind: k })} />
                <span>{KIND_NAME[k]}</span>
              </label>
            ))}
          </div>
        </fieldset>
        <div className="f2">
          <Field maxLength={TEXT_MAX.gstinTyped} label="Supplier GSTIN" value={v.gstin} onChange={(e) => setV({ ...v, gstin: e.target.value })} error={fieldError("supplier_gstin")} />
          <Field maxLength={TEXT_MAX.purchaseText} label="Supplier name (optional)" value={v.name} onChange={(e) => setV({ ...v, name: e.target.value })} error={fieldError("supplier_name")} />
          <Field maxLength={TEXT_MAX.docNumber} label="Note number" value={v.number} onChange={(e) => setV({ ...v, number: e.target.value })} error={fieldError("note_number")} />
          <Field label="Note date" type="date" value={v.date} onChange={(e) => setV({ ...v, date: e.target.value })} error={fieldError("note_date")} />
          <Field
            maxLength={TEXT_MAX.docNumber}
            label="Original invoice number (optional)"
            value={v.original}
            onChange={(e) => setV({ ...v, original: e.target.value })}
            error={fieldError("original_number")}
            hint="Only if the note prints one. If it's a bill you confirmed here, the note goes on that bill."
          />
          <Field label="Original invoice date (optional)" type="date" value={v.originalDate} onChange={(e) => setV({ ...v, originalDate: e.target.value })} error={fieldError("original_date")} />
        </div>
        {/* Inputs line up at the bottom even where a label wraps onto two lines. */}
        <div className="f5" style={{ alignItems: "end" }}>
          {AMOUNTS.map(([name, label]) => (
            <Field
              maxLength={TEXT_MAX.amount}
              key={name}
              label={label}
              inputMode="decimal"
              value={v.amounts[name]}
              onChange={(e) => setV({ ...v, amounts: { ...v.amounts, [name]: e.target.value } })}
              error={fieldError(name)}
            />
          ))}
        </div>
        <div className="savebar">
          <Button type="submit" busy={pending}>
            {submitLabel ? submitLabel(v) : `Add the ${v.kind} note`}
          </Button>
          <fieldset className="seg2-field">
            <legend className="visually-hidden">This note is for</legend>
            <div className="seg2">
              {(["resale", "business_use"] as const).map((p) => (
                <label key={p}>
                  <input type="radio" name="note-purpose" value={p} checked={v.purpose === p} onChange={() => setV({ ...v, purpose: p })} />
                  <span>{PURPOSE_NAME[p]}</span>
                </label>
              ))}
            </div>
          </fieldset>
          <label className="check">
            <input type="checkbox" checked={v.reverseCharge} onChange={(e) => setV({ ...v, reverseCharge: e.target.checked })} /> Reverse charge
          </label>
        </div>
      </fieldset>
      {error && !onAmount && !HEAD_FIELDS.includes(error.field ?? "") && <Banner tone="error">{errorText(error)}</Banner>}
    </form>
  );
}
