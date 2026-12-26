import { useMutation } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { dayBefore, formatDate, todayIst } from "../../format/dates";
import { formatRate } from "../../format/money";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { Field } from "../../kit/Field";
import { SelectField } from "../../kit/SelectField";
import { useGstRates } from "./useGstRates";

type Detail = components["schemas"]["ProductDetailOut"];
type Rate = components["schemas"]["RateOut"];
type Action = { kind: "void"; rate: Rate };

const PROMPT = {
  void: { label: "Why is this rate wrong?", button: "Void rate" },
} as const;

const SOURCE: Record<Rate["source"], string> = { manual: "Typed in", csv_import: "From a product file" };

/** "Until" is the day before the next live rate starts: the server's valid_until is exclusive. */
const until = (r: Rate) => (r.valid_until ? formatDate(dayBefore(r.valid_until)) : "");
/** Where the rate came from and the day (in India) it was added; who added it is in Activity. */
const added = (r: Rate) => `${SOURCE[r.source]}, ${formatDate(todayIst(new Date(r.added_at)))}`;

/**
 * M8 rate history (LLD-3 §5, §10). Rows are insert-only: a wrong rate is voided with a reason
 * and a new one added. A rate carries no "confirmed with CA" mark (#832): the rate the seller
 * enters is the one their invoices and returns use from that date.
 */
export function RateHistory(props: {
  businessId: string;
  product: Detail;
  canEdit: boolean; // catalog.edit: void and add
  locked: boolean; // the form above has unsaved edits, which a new version would drop
  onSaved: (p: Detail) => void;
}) {
  const { businessId, product, canEdit, locked, onSaved } = props;
  const path = { business_id: businessId, product_id: product.id };
  const key = useRef(crypto.randomUUID());
  const [validFrom, setValidFrom] = useState(todayIst());
  const [rate, setRate] = useState("");
  const [action, setAction] = useState<Action | null>(null);
  const [text, setText] = useState("");
  // Only a taxable product takes a rate; an older history stays visible for the others.
  const taxable = product.tax_category === "taxable";
  const rates = useGstRates(validFrom, taxable);
  const chosenRate = rates.data?.includes(rate) ? rate : "";
  useEffect(() => {
    if (rates.data && rate && !rates.data.includes(rate)) setRate("");
  }, [rates.data, rate]);

  const add = useMutation<Detail, ApiError>({
    mutationFn: () =>
      call(() =>
        api.POST("/api/v1/b/{business_id}/products/{product_id}/rates", {
          params: { path, header: { "Idempotency-Key": key.current } },
          body: { rate: chosenRate, valid_from: validFrom },
        }),
      ),
    onSuccess: (p) => {
      key.current = crypto.randomUUID(); // the next rate is a new request
      setRate("");
      onSaved(p);
    },
  });

  const act = useMutation<Detail, ApiError, Action>({
    mutationFn: ({ rate: r }) => {
      const params = { params: { path: { ...path, rate_id: r.id } } };
      const words = text.trim() || null;
      return call(() => api.POST("/api/v1/b/{business_id}/products/{product_id}/rates/{rate_id}/void", { ...params, body: { reason: words } }));
    },
    onSuccess: (p) => {
      setAction(null);
      setText("");
      onSaved(p);
    },
  });

  const start = (kind: Action["kind"], r: Rate) => {
    act.reset();
    setText("");
    setAction({ kind, rate: r });
  };
  const words = (e: ApiError | null) => (e ? e.fix ?? (e.message || errorText(e)) : undefined);
  const submitAdd = (e: FormEvent) => {
    e.preventDefault();
    add.mutate();
  };
  const submitAct = (e: FormEvent) => {
    e.preventDefault();
    if (action) act.mutate(action);
  };

  return (
    <section className="card" aria-labelledby="rates">
      <h2 id="rates">GST rate history</h2>
      {product.rate_changed_within_warning_window && (
        <Banner>This product's GST rate changed recently. Check invoices dated around the change.</Banner>
      )}
      {locked && <p className="hint">Save or undo your changes to the details above before changing rates.</p>}
      <table className="products">
        <thead>
          <tr>
            <th scope="col">GST rate</th>
            <th scope="col">From</th>
            <th scope="col">Until</th>
            <th scope="col">Added</th>
            <th scope="col">
              <span className="visually-hidden">Actions</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {product.rates.map((r) => {
            return (
              <tr key={r.id}>
                <td data-label="GST rate">{r.voided ? <s>{formatRate(r.rate)}</s> : formatRate(r.rate)}</td>
                <td data-label="From">{formatDate(r.valid_from)}</td>
                <td data-label="Until">{r.voided ? "" : until(r)}</td>
                <td data-label="Added">
                  {added(r)}
                  {r.voided && (
                    <>
                      {" "}
                      <span className="tag">Voided</span>
                    </>
                  )}
                </td>
                <td>
                  {canEdit && !r.voided && (
                    <Button type="button" variant="link" disabled={locked} onClick={() => start("void", r)}>
                      Void
                    </Button>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>

      {action && (
        <form onSubmit={submitAct} noValidate aria-label={`${PROMPT[action.kind].button} ${formatRate(action.rate.rate)} from ${formatDate(action.rate.valid_from)}`}>
          <Field label={PROMPT[action.kind].label} value={text} onChange={(e) => setText(e.target.value)} error={words(act.error)} />
          <div className="actions">
            <Button type="submit" busy={act.isPending} disabled={locked}>
              {PROMPT[action.kind].button}
            </Button>{" "}
            <Button type="button" variant="link" onClick={() => setAction(null)}>
              Cancel
            </Button>
          </div>
        </form>
      )}

      {canEdit && taxable && (
      <form onSubmit={submitAdd} noValidate aria-labelledby="add-rate">
        <h3 id="add-rate">Add a new rate from a date</h3>
        <Field label="New rate applies from" type="date" value={validFrom} onChange={(e) => setValidFrom(e.target.value)} />
        <SelectField
          label="New GST rate"
          options={(rates.data ?? []).map((r) => ({ value: r, label: formatRate(r) }))}
          value={chosenRate}
          onChange={(e) => setRate(e.target.value)}
          hint="This rate goes on your invoices and GST returns from that date. The list is the GST rates in force then."
          error={words(add.error) ?? (rates.error ? errorText(rates.error) : undefined)}
        />
        <div className="actions">
          <Button type="submit" busy={add.isPending} disabled={locked}>
            Add rate
          </Button>
        </div>
      </form>
      )}
    </section>
  );
}
