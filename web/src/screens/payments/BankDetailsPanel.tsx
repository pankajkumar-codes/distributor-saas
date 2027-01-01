import { useEffect, useState } from "react";

import { errorText } from "../../api/errors";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { ConfirmChange } from "../../kit/ConfirmChange";
import { Field } from "../../kit/Field";
import { SelectField } from "../../kit/SelectField";
import { useSingleFlight } from "../../kit/singleFlight";
import { bankText, removeBankText } from "../settings/changeTexts";
import { useRemoveBankAccount, useSaveBankAccount, type BankAccount } from "./usePayments";

const EMPTY = { account_name: "", account_number: "", ifsc: "", bank_name: "", branch: "", account_type: "" };
type Form = typeof EMPTY;
const TYPES = [
  { value: "current", label: "Current" },
  { value: "savings", label: "Savings" },
  { value: "cash_credit", label: "Cash credit" },
  { value: "overdraft", label: "Overdraft" },
];
const formOf = (a: BankAccount | undefined): Form =>
  a ? { account_name: a.account_name, account_number: a.account_number, ifsc: a.ifsc, bank_name: a.bank_name, branch: a.branch ?? "", account_type: a.account_type ?? "" } : EMPTY;

/** As the server keeps them: no spaces or hyphens, capital letters. */
const tidy = (f: Form): Form => ({
  account_name: f.account_name.trim().replace(/\s+/g, " "),
  account_number: f.account_number.replace(/[\s-]/g, "").toUpperCase(),
  ifsc: f.ifsc.replace(/\s/g, "").toUpperCase(),
  bank_name: f.bank_name.trim().replace(/\s+/g, " "),
  branch: f.branch.trim().replace(/\s+/g, " "),
  account_type: f.account_type,
});

/** What the server would refuse, said before the pop-up asks anything. The server checks again. */
function mistakes(f: Form): Partial<Form> {
  const e: Partial<Form> = {};
  if (!f.account_name) e.account_name = "Enter the name on the bank account";
  if (!/^[A-Z0-9]{5,35}$/.test(f.account_number)) e.account_number = "Enter the account number as it is on your cheque or passbook";
  if (!/^[A-Z]{4}0[A-Z0-9]{6}$/.test(f.ifsc)) e.ifsc = "Enter the 11-character IFSC, like ABCD0123456. The fifth character is a zero";
  if (!f.bank_name) e.bank_name = "Enter the bank's name";
  return e;
}

/** The bank details printed on invoices issued from now on, for NEFT, RTGS and IMPS (#990). */
export function BankDetailsPanel({ businessId, saved }: { businessId: string; saved: BankAccount | undefined }) {
  const [form, setForm] = useState<Form>(EMPTY);
  const [wrong, setWrong] = useState<Partial<Form>>({});
  const [asking, setAsking] = useState<"save" | "remove" | null>(null);
  const [said, setSaid] = useState("");
  const once = useSingleFlight();
  const version = saved?.version ?? 0;
  useEffect(() => {
    setForm(formOf(saved));
    setWrong({});
    // The version stands for the saved values: saving the UPI ID must not undo what is being typed here.
  }, [version]);
  const save = useSaveBankAccount(businessId, () => setSaid("Saved."));
  const remove = useRemoveBankAccount(businessId, () => setSaid("Removed."));
  const busy = save.isPending || remove.isPending;
  const error = save.error ?? remove.error;
  const field = (name: keyof Form) => ({
    value: form[name],
    onChange: (e: { target: { value: string } }) => {
      setForm({ ...form, [name]: e.target.value });
      setWrong({ ...wrong, [name]: undefined });
    },
    error: wrong[name] ?? (error?.field === name ? error.message : undefined),
  });
  const press = () => {
    const f = tidy(form);
    const e = mistakes(f);
    setSaid("");
    setWrong(e);
    save.reset();
    remove.reset();
    if (Object.keys(e).length === 0) {
      setForm(f);
      setAsking("save");
    }
  };
  const go = () =>
    once((done) => {
      setSaid("");
      save.reset();
      remove.reset();
      const sent =
        asking === "remove"
          ? remove.mutateAsync(version)
          : save.mutateAsync({ ...form, branch: form.branch || null, account_type: (form.account_type || null) as BankAccount["account_type"], version });
      sent
        .catch(() => undefined)
        .finally(() => {
          setAsking(null);
          done();
        });
    });
  return (
    <section className="panel" aria-labelledby="bank-h">
      <div className="panel-h">
        <h2 id="bank-h">Bank details for NEFT, RTGS and IMPS</h2>
      </div>
      <div className="pad">
        <div className="grid2">
          <Field label="Account name" required autoComplete="off" maxLength={100} {...field("account_name")} />
          <Field label="Account number" required className="num" autoComplete="off" maxLength={60} {...field("account_number")} />
          <Field label="IFSC" required className="num" autoComplete="off" autoCapitalize="characters" maxLength={20} {...field("ifsc")} />
          <Field label="Bank name" required autoComplete="off" maxLength={100} {...field("bank_name")} />
          <Field label="Branch (optional)" autoComplete="off" maxLength={100} {...field("branch")} />
          <SelectField label="Account type (optional)" options={TYPES} placeholder="Not shown" {...field("account_type")} />
        </div>
        {error && !error.field && <Banner tone="error">{error.fix ? `${error.message}. ${error.fix}.` : errorText(error)}</Banner>}
        {said && !busy && <p className="hint" role="status">{said}</p>}
        <div className="row">
          <Button type="button" busy={save.isPending} disabled={remove.isPending} onClick={press}>
            Save bank details
          </Button>
          {saved && (
            <Button type="button" variant="secondary" disabled={busy} onClick={() => setAsking("remove")}>
              Remove bank details
            </Button>
          )}
        </div>
      </div>
      {asking && <ConfirmChange text={asking === "save" ? bankText(form) : removeBankText} busy={busy} onConfirm={go} onBack={() => setAsking(null)} />}
    </section>
  );
}
