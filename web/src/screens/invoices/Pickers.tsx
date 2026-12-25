import { useQuery } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { formatRupees } from "../../format/money";
import { useDebounced } from "../../kit/useDebounced";
import { gstText, hsnText } from "./lineFacts";
import { TEXT_MAX } from "../../kit/limits";

type Customer = components["schemas"]["CustomerOut"];
type Product = components["schemas"]["ProductOut"];

type Props<T> = {
  businessId: string;
  label: string;
  placeholder?: string;
  error?: string;
  onPick: (item: T) => void;
  /** Shown under the results when nothing matches, e.g. a link to add one. */
  none?: ReactNode;
};

/**
 * A search box over a list route (mocks v16): nothing is suggested before a letter is typed;
 * from the first letter the server's own search answers. Picking a result calls onPick and
 * clears the box. The server scopes the search to this business.
 */
function Picker<T extends { id: string }>({ label, placeholder, error, onPick, none, kind, businessId, show, fetchItems }: Props<T> & {
  kind: "customers";
  show: (i: T) => ReactNode;
  fetchItems: (q: string) => Promise<{ items: T[] }>;
}) {
  const [text, setText] = useState("");
  const q = useDebounced(text.trim(), 200);
  const found = useQuery<{ items: T[] }, ApiError>({
    queryKey: ["b", businessId, "picker", kind, q],
    enabled: q.length > 0,
    queryFn: () => fetchItems(q),
  });
  const id = useId();
  const items = found.data?.items ?? [];
  const open = text.trim().length > 0 && q.length > 0;
  return (
    <div className="pick">
      <input maxLength={TEXT_MAX.search}
        id={id}
        className="inp"
        type="search"
        autoComplete="off"
        aria-label={label}
        placeholder={placeholder ?? label}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => e.key === "Escape" && setText("")}
        aria-invalid={error ? true : undefined}
      />
      {error && <p className="error">{error}</p>}
      {open && (found.error || found.isSuccess) && (
        <div className="results drop-res" role="region" aria-label={`${label} results`}>
          {found.error && <p className="empty error">{errorText(found.error)}</p>}
          {found.isSuccess && items.length === 0 && (
            <p className="empty">
              Nothing matches “{q}”. {none}
            </p>
          )}
          {items.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => {
                onPick(item);
                setText("");
              }}
            >
              {show(item)}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

const query = (q: string) => ({ status: "active" as const, q, limit: 8 });

export const CustomerPicker = (p: Props<Customer> & { stateNames: Record<string, string> }) => (
  <Picker<Customer>
    {...p}
    kind="customers"
    show={(c) => (
      <>
        <b>{c.name}</b>
        <span className="sub2">
          {c.gstin ? <span className="num">GSTIN {c.gstin}</span> : "No GSTIN (unregistered)"}
          {c.billing?.state_code ? ` · ${p.stateNames[c.billing.state_code] ?? c.billing.state_code}` : ""}
        </span>
      </>
    )}
    fetchItems={(q) => call(() => api.GET("/api/v1/b/{business_id}/customers", { params: { path: { business_id: p.businessId }, query: query(q) } }))}
  />
);

const PRODUCTS_SHOWN = 20;

/**
 * The product search on an invoice (#784). Every result has a tick box: ticking adds the product at once and the list stays
 * open, so one search can add several; unticking takes it off again. Done, Escape, a click elsewhere or tabbing away
 * closes the list. A product that was on the invoice before the list opened is ticked and locked (#427), so a quantity or
 * rate already typed for it is never lost here.
 */
export function ProductPicker({ businessId, label, placeholder, none, chosen, onAdd, onRemove }: {
  businessId: string;
  label: string;
  placeholder: string;
  none: ReactNode;
  /** The products on the invoice now. */
  chosen: ReadonlySet<string>;
  onAdd: (p: Product) => void;
  onRemove: (productId: string) => void;
}) {
  const [text, setText] = useState("");
  const [added, setAdded] = useState<string[]>([]); // ticked since the list opened: only these can be unticked
  const box = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const q = useDebounced(text.trim(), 200);
  const found = useQuery<{ items: Product[]; has_more: boolean }, ApiError>({
    queryKey: ["b", businessId, "picker", "products", q],
    enabled: q.length > 0,
    queryFn: () =>
      call(() =>
        api.GET("/api/v1/b/{business_id}/products", {
          params: { path: { business_id: businessId }, query: { status: "active", q, limit: PRODUCTS_SHOWN } },
        }),
      ),
  });
  const items = found.data?.items ?? [];
  const open = text.trim().length > 0 && q.length > 0;
  const close = () => {
    setText("");
    setAdded([]);
  };
  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => {
      if (!box.current?.contains(e.target as Node)) close();
    };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, [open]);
  const toggle = (p: Product, on: boolean) => {
    if (on) onAdd(p);
    else onRemove(p.id);
    setAdded((ids) => (on ? [...ids, p.id] : ids.filter((id) => id !== p.id)));
  };
  return (
    <div
      className="pick"
      ref={box}
      onBlur={(e) => {
        if (open && e.relatedTarget && !e.currentTarget.contains(e.relatedTarget)) close();
      }}
      onKeyDown={(e) => {
        if (e.key !== "Escape" || !open) return;
        close();
        input.current?.focus();
      }}
    >
      <input
        ref={input}
        maxLength={TEXT_MAX.search}
        className="inp"
        type="search"
        autoComplete="off"
        aria-label={label}
        placeholder={placeholder}
        value={text}
        onChange={(e) => (e.target.value.trim() ? setText(e.target.value) : close())}
      />
      {open && (found.error || found.isSuccess) && (
        <div className="results drop-res drop-multi" role="region" aria-label={`${label} results`}>
          <div className="drop-list">
            {found.error && <p className="empty error">{errorText(found.error)}</p>}
            {found.isSuccess && items.length === 0 && (
              <p className="empty">
                Nothing matches “{q}”. {none}
              </p>
            )}
            {items.map((x) => {
              const on = chosen.has(x.id);
              const locked = on && !added.includes(x.id);
              return (
                <label key={x.id} className={locked ? "tick taken" : "tick"}>
                  <input
                    type="checkbox"
                    checked={on}
                    disabled={locked}
                    onChange={(e) => !locked && toggle(x, e.target.checked)}
                    onKeyDown={(e) => {
                      if (e.key !== "Enter") return;
                      e.preventDefault(); // Enter would save the draft; here it ticks, like Space
                      toggle(x, !on);
                    }}
                  />
                  <span>
                    <b>{x.name}</b> <span className="sub2 num inline">{x.code}</span>
                    <span className="sub2">
                      {hsnText(x.hsn)} · {gstText(x)} · {x.uqc} · Rate {/^0*(\.0*)?$/.test(x.sale_rate) ? "—" : formatRupees(x.sale_rate)}
                    </span>
                    {locked && <span className="sub2 taken-note">Already on this invoice. Change its quantity in the list below.</span>}
                  </span>
                </label>
              );
            })}
          </div>
          <div className="drop-foot">
            <span role="status">
              {added.length > 0
                ? `${added.length} ${added.length === 1 ? "product" : "products"} added.`
                : items.length > 0
                  ? "Tick every product you want to add."
                  : ""}
              {found.data?.has_more ? ` Showing the first ${items.length}. Type more to find others.` : ""}
            </span>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => {
                close();
                input.current?.focus();
              }}
            >
              Done
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

type Address = Customer["billing"];
export const addressText = (a: Address | null | undefined, stateNames: Record<string, string>) =>
  a ? [a.line1, a.line2, a.city, a.pin, a.state_code && `${stateNames[a.state_code] ?? ""} (${a.state_code})`.trim()].filter(Boolean).join(", ") : "";

/**
 * The customer on the invoice (#384): name, GSTIN and billing address, with Change to pick another. The details come from the
 * customer record (already in the cache after a pick; read once when a saved draft is opened). If that read fails, the
 * name alone is shown, which is what the draft itself stores.
 */
export function ChosenCustomer({ businessId, customerId, name, stateNames, onChange }: {
  businessId: string;
  customerId: string;
  name: string;
  stateNames: Record<string, string>;
  onChange: () => void;
}) {
  const found = useQuery<Customer, ApiError>({
    queryKey: ["b", businessId, "customer", customerId],
    staleTime: 5 * 60_000,
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/customers/{customer_id}", { params: { path: { business_id: businessId, customer_id: customerId } } })),
  });
  const c = found.data;
  const billing = addressText(c?.billing, stateNames);
  const delivery = c && !c.delivery_same_as_billing ? addressText(c.delivery, stateNames) : "";
  return (
    <section className="ccard" aria-label="Customer">
      <b>{c?.name ?? name}</b>
      <button type="button" className="btn btn-secondary btn-sm" onClick={onChange}>
        Change
      </button>
      {c && (
        // #439: GSTIN, Bill to and Ship to each on a line of their own inside the box
        <span className="sub2 clines">
          <span className={c.gstin ? "num" : undefined}>{c.gstin ? `GSTIN ${c.gstin}` : "No GSTIN (unregistered)"}</span>
          {billing && <span>Bill to: {billing}</span>}
          {delivery && <span>Ship to: {delivery}</span>}
        </span>
      )}
    </section>
  );
}
