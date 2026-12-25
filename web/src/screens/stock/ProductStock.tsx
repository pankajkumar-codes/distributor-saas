import { useState, type FormEvent } from "react";

import { errorText } from "../../api/errors";
import { formatDate, todayIst } from "../../format/dates";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { Field } from "../../kit/Field";
import { Loading } from "../../kit/Loading";
import { SelectField } from "../../kit/SelectField";
import { useAddStock, useMovements, useProductStock, useUndoMovement, type Movement, type StockEntry } from "./useStock";

type Mode = "opening" | "add" | "remove";
const MODE_NAME: Record<Mode, string> = { opening: "Opening stock", add: "Add", remove: "Remove" };
const OTHER = "Other";
/** The reasons offered for a change by hand (#797, backlog E3-3). "Other" asks for the reason in words. */
export const REASONS: Record<"add" | "remove", string[]> = {
  add: ["Received without a bill", "Count correction", "Returned without a credit note", OTHER],
  remove: ["Damaged", "Expired", "Lost or stolen", "Free sample", "Own use", "Count correction", OTHER],
};
const QTY = /^\d{1,12}(\.\d{1,3})?$/;
const COST = /^\d{1,16}(\.\d{1,2})?$/;

type Form = { mode: Mode; quantity: string; date: string; cost: string; reason: string; other: string };

/** What the form sends, or the problem to show; the server checks everything again. */
export function stockEntry(f: Form, today: string): StockEntry | { problem: string; field: string } {
  const quantity = f.quantity.trim();
  if (!QTY.test(quantity) || Number(quantity) === 0) return { problem: "Enter a quantity above zero, like 12 or 2.5", field: "quantity" };
  if (!f.date || f.date > today) return { problem: "Pick a date that isn't in the future", field: "occurred_on" };
  if (f.mode === "opening") {
    const cost = f.cost.trim();
    if (cost && !COST.test(cost)) return { problem: "Use a price with at most 2 decimals", field: "unit_cost" };
    return { kind: "opening", quantity, occurred_on: f.date, unit_cost: cost || null };
  }
  const reason = f.reason === OTHER ? f.other.trim() : f.reason;
  if (!reason) return { problem: f.reason === OTHER ? "Say why in a few words" : "Choose a reason", field: "reason" };
  return { kind: "adjustment", quantity: f.mode === "remove" ? `-${quantity}` : quantity, occurred_on: f.date, reason };
}

/** How a history row reads. */
// Opening stock entered after stock was turned on again (#800) is stored as an adjustment with this reason.
const REOPENING = "Opening stock (stock turned on again)";

export function movementLabel(m: Movement): string {
  if (m.kind === "adjustment" && m.reason === REOPENING) return "Opening stock";
  switch (m.kind) {
    case "opening":
      return "Opening stock";
    case "purchase_in":
      return "Purchase invoice";
    case "sale_out":
      return m.source_type === "sales_debit_note" ? "Debit note" : m.is_practice ? "Sold (practice invoice)" : "Sold";
    case "return_in":
      return "Returned (credit note)";
    case "written_off":
      return "Written off (damaged return)";
    case "reversal":
      return "Undone";
    default:
      return m.quantity.startsWith("-") ? "Removed by hand" : "Added by hand";
  }
}

const signed = (q: string) => (q.startsWith("-") ? `−${q.slice(1)}` : `+${q}`);

/**
 * A product's stock (#797): what is on hand, a form to enter opening stock (once) or add or remove stock with a reason,
 * and every movement with its reason. Nothing is edited: a change by hand is undone by a new, opposite entry.
 */
export function ProductStock({ businessId, productId, canEdit }: { businessId: string; productId: string; canEdit: boolean }) {
  const line = useProductStock(businessId, productId);
  const moves = useMovements(businessId, productId);
  if (line.isPending) return <Loading query={line} />;
  if (line.error) return <Banner tone="error">{errorText(line.error)}</Banner>;
  const item = line.data;
  return (
    <>
      <section className="panel pad" aria-labelledby="onhand-h">
        <h2 id="onhand-h">In stock now</h2>
        <p className="num stock-now">
          {item.on_hand} {item.uqc}{" "}
          {item.no_stock && <span className="chip chip-warn">No stock</span>}
        </p>
        <p className="hint">Purchase invoices you confirm add stock and invoices you issue take it out. Use the form below for anything else.</p>
      </section>
      {canEdit && <AddStock businessId={businessId} productId={productId} uqc={item.uqc} hasOpening={item.has_opening} />}
      <section className="panel" aria-labelledby="history-h">
        <div className="panel-h">
          <h2 id="history-h">Stock history</h2>
        </div>
        {moves.isPending && <Loading query={moves} />}
        {moves.error && <Banner tone="error">{errorText(moves.error)}</Banner>}
        {moves.data?.items.length === 0 && <p className="empty">No stock movements yet.</p>}
        {!!moves.data?.items.length && (
          <History businessId={businessId} items={moves.data.items} uqc={item.uqc} canEdit={canEdit} more={moves.data.has_more} />
        )}
      </section>
    </>
  );
}

function AddStock({ businessId, productId, uqc, hasOpening }: { businessId: string; productId: string; uqc: string; hasOpening: boolean }) {
  const today = todayIst();
  const fresh = (mode: Mode): Form => ({ mode, quantity: "", date: today, cost: "", reason: "", other: "" });
  const [form, setForm] = useState<Form>(fresh(hasOpening ? "add" : "opening"));
  const [problem, setProblem] = useState<{ problem: string; field: string } | null>(null);
  const [done, setDone] = useState("");
  const add = useAddStock(businessId, productId);
  const modes: Mode[] = hasOpening ? ["add", "remove"] : ["opening", "add", "remove"];
  const mode = modes.includes(form.mode) ? form.mode : "add";
  const err = add.error;
  const fieldError = (field: string) => (problem?.field === field ? problem.problem : err?.field === field ? err.message : undefined);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const entry = stockEntry({ ...form, mode }, today);
    if ("problem" in entry) return setProblem(entry);
    setProblem(null);
    setDone("");
    add.mutate(entry, {
      onSuccess: () => {
        setDone(mode === "opening" ? `Opening stock of ${form.quantity.trim()} ${uqc} saved.` : `${mode === "add" ? "Added" : "Removed"} ${form.quantity.trim()} ${uqc}.`);
        setForm(fresh(mode === "opening" ? "add" : mode));
      },
    });
  };

  return (
    <section className="panel pad" aria-labelledby="addstock-h">
      <h2 id="addstock-h">Add stock</h2>
      <form noValidate onSubmit={submit}>
        <fieldset className="seg2-field">
          <legend className="visually-hidden">What are you entering?</legend>
          <div className="seg2">
            {modes.map((m) => (
              <label key={m}>
                <input type="radio" name="stock-mode" value={m} checked={mode === m} onChange={() => setForm({ ...form, mode: m, reason: "", other: "" })} />
                <span>{MODE_NAME[m]}</span>
              </label>
            ))}
          </div>
        </fieldset>
        <p className="hint">
          {mode === "opening"
            ? "What you had on the shelf before you started using Kartaa. It can be entered once; change it later with Add or Remove."
            : mode === "add"
              ? "Stock that came in without a purchase invoice in Kartaa, or a count that was too low."
              : "Stock that went out without an invoice: damaged, expired, a sample, or a count that was too high."}
        </p>
        <div className="f2">
          <Field label={`Quantity (${uqc})`} inputMode="decimal" maxLength={16} value={form.quantity} onChange={(e) => setForm({ ...form, quantity: e.target.value })} error={fieldError("quantity")} />
          <Field label={mode === "opening" ? "Stock as of" : "Date"} type="date" max={today} value={form.date} onChange={(e) => setForm({ ...form, date: e.target.value })} error={fieldError("occurred_on")} />
        </div>
        {mode === "opening" ? (
          <Field
            label="Cost per 1 qty, excl. GST (optional)"
            inputMode="decimal"
            maxLength={20}
            value={form.cost}
            onChange={(e) => setForm({ ...form, cost: e.target.value })}
            hint="Kept for your records. Kartaa does not work out profit from it yet."
            error={fieldError("unit_cost")}
          />
        ) : (
          <div className="f2">
            <SelectField
              label="Reason"
              placeholder="Choose a reason"
              options={REASONS[mode].map((r) => ({ value: r, label: r }))}
              value={form.reason}
              onChange={(e) => setForm({ ...form, reason: e.target.value })}
              error={form.reason === OTHER ? undefined : fieldError("reason")}
            />
            {form.reason === OTHER && (
              <Field label="Say why" maxLength={300} value={form.other} onChange={(e) => setForm({ ...form, other: e.target.value })} error={fieldError("reason")} />
            )}
          </div>
        )}
        {err && !err.field && <Banner tone="error">{err.fix ?? (err.message || errorText(err))}</Banner>}
        {done && <p role="status">{done}</p>}
        <Button type="submit" busy={add.isPending}>
          {mode === "opening" ? "Save opening stock" : mode === "add" ? "Add to stock" : "Remove from stock"}
        </Button>
      </form>
    </section>
  );
}

function History({ businessId, items, uqc, canEdit, more }: { businessId: string; items: Movement[]; uqc: string; canEdit: boolean; more: boolean }) {
  const undo = useUndoMovement(businessId);
  const [asking, setAsking] = useState<string | null>(null);
  return (
    <>
      {undo.error && <Banner tone="error">{undo.error.fix ?? (undo.error.message || errorText(undo.error))}</Banner>}
      <div className="tablewrap">
        <table className="ltable">
          <thead>
            <tr>
              <th scope="col">Date</th>
              <th scope="col">What</th>
              <th scope="col" className="r">
                Quantity
              </th>
              {canEdit && <th scope="col"><span className="visually-hidden">Undo</span></th>}
            </tr>
          </thead>
          <tbody>
            {items.map((m) => {
              const undoable = canEdit && m.kind === "adjustment" && m.reason !== REOPENING && !m.reversed_by_id;
              return (
                <tr key={m.id}>
                  <td className="num">{formatDate(m.occurred_on)}</td>
                  <td>
                    {movementLabel(m)}
                    {m.reason && <div className="sub2">{m.reason}</div>}
                    {m.reversed_by_id && <div className="sub2">Undone later</div>}
                  </td>
                  <td className="r num">
                    {signed(m.quantity)} {uqc}
                  </td>
                  {canEdit && (
                    <td className="r">
                      {undoable &&
                        (asking === m.id ? (
                          <span className="row undo-ask">
                            <Button
                              variant="secondary"
                              busy={undo.isPending}
                              onClick={() => undo.mutate({ movementId: m.id, reason: "Entered by mistake" }, { onSettled: () => setAsking(null) })}
                            >
                              Yes, undo
                            </Button>
                            <Button variant="link" onClick={() => setAsking(null)}>
                              Keep
                            </Button>
                          </span>
                        ) : (
                          <Button variant="link" aria-label={`Undo ${movementLabel(m).toLowerCase()} on ${formatDate(m.occurred_on)}`} onClick={() => setAsking(m.id)}>
                            Undo
                          </Button>
                        ))}
                    </td>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {more && <p className="hint">Showing the latest 50 movements.</p>}
    </>
  );
}
