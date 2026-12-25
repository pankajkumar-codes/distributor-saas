import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { todayIst } from "../../src/format/dates";
import { movementLabel, stockEntry } from "../../src/screens/stock/ProductStock";
import { fakeApi } from "./fakeApi";

vi.mock("../../src/features", () => ({ FEATURES: { invoicing: true } })); // R2 screens

const B = "/api/v1/b/b-1";
const P = `${B}/products/p-1`;
const me = (role = "owner") => ({ status: 200, body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: null, role }] } });
const product = {
  id: "p-1", code: "SOAP-1", name: "Neem soap", hsn: "3401", uqc: "NOS", sale_rate: "45.00", mrp: "53.10", rate_from_mrp: "45.00", barcode: null,
  tax_category: "taxable", has_cess: false, status: "active", version: 3, in_use: false, rate_on: null, warnings: [], rate_changed_within_warning_window: false, rates: [],
};
const line = (over: Record<string, unknown> = {}) => ({
  product_id: "p-1", code: "SOAP-1", name: "Neem soap", uqc: "NOS", status: "active", sale_rate: "45.00", price_needed: false, on_hand: "0.000", no_stock: true, has_opening: false, ...over,
});
const move = (over: Record<string, unknown> = {}) => ({
  id: "m-1", product_id: "p-1", kind: "opening", quantity: "40.000", occurred_on: "2026-11-01", source_type: null, source_id: null, source_line_id: null,
  unit_cost: null, is_practice: false, reverses_id: null, reversed_by_id: null, reason: null, created_at: "2026-11-01T10:00:00Z", created_by: "u-1", is_opening: (over.kind ?? "opening") === "opening", ...over,
});

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply("/api/v1/auth/refresh", { status: 200, body: { access_token: "t", expires_in: 3600 } });
  server.reply(`${B}/units`, { status: 200, body: [{ code: "NOS", name: "Numbers" }] });
  server.reply(`GET ${P}`, { status: 200, body: product });
});
afterEach(() => vi.unstubAllGlobals());
const open = (role = "owner", stockOn = true) => {
  server.reply("/api/v1/me/businesses", me(role), me(role));
  server.reply(`${B}/profile`, { status: 200, body: { stock_tracking: stockOn, stock_since: stockOn ? "2026-11-01T09:00:00Z" : null, version: 1 } });
  window.history.replaceState(null, "", "/b/b-1/products/p-1?tab=stock");
  render(<App />);
};

describe("adding stock by hand (#797)", () => {
  it("enters opening stock once, then offers Add and Remove", async () => {
    server.reply(`${P}/stock`, { status: 200, body: line() }, { status: 200, body: line({ on_hand: "40.000", no_stock: false, has_opening: true }) });
    server.reply(`${P}/stock-movements`, { status: 200, body: { items: [], has_more: false } }, { status: 200, body: { items: [move()], has_more: false } });
    server.reply(`POST ${P}/opening-stock`, { status: 201, body: move() });
    open();
    expect(await screen.findByText("No stock movements yet.")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Opening stock" })).toBeChecked();
    fireEvent.change(screen.getByLabelText("Quantity (NOS)"), { target: { value: "40" } });
    fireEvent.change(screen.getByLabelText("Stock as of"), { target: { value: "2026-11-01" } });
    fireEvent.change(screen.getByLabelText(/Cost per 1 qty/), { target: { value: "30.50" } });
    fireEvent.click(screen.getByRole("button", { name: "Save opening stock" }));
    expect(await screen.findByText("Opening stock of 40 NOS saved.")).toBeInTheDocument();
    const sent = server.sent.find((s) => s.path === `${P}/opening-stock`)!;
    expect(sent.body).toEqual({ quantity: "40", occurred_on: "2026-11-01", unit_cost: "30.50" });
    expect(sent.headers.get("Idempotency-Key")).toBeTruthy();
    await waitFor(() => expect(screen.queryByRole("radio", { name: "Opening stock" })).toBeNull());
    expect(screen.getByRole("radio", { name: "Add" })).toBeChecked();
    expect(await screen.findByText("+40.000 NOS")).toBeInTheDocument();
  });

  it("removes stock with a reason as a negative adjustment, and undoes it with a new entry", async () => {
    const adj = move({ id: "m-2", kind: "adjustment", quantity: "-2.000", occurred_on: "2026-11-18", reason: "Damaged" });
    server.reply(`${P}/stock`, { status: 200, body: line({ on_hand: "40.000", no_stock: false, has_opening: true }) });
    server.reply(`${P}/stock-movements`, { status: 200, body: { items: [move()], has_more: false } }, { status: 200, body: { items: [adj, move()], has_more: false } });
    server.reply(`POST ${P}/stock-adjustments`, { status: 201, body: adj });
    open();
    await screen.findByText("+40.000 NOS");
    fireEvent.click(screen.getByRole("radio", { name: "Remove" }));
    fireEvent.change(screen.getByLabelText("Quantity (NOS)"), { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: "Remove from stock" }));
    expect(await screen.findByText("Choose a reason", { selector: "p" })).toBeInTheDocument();
    expect(server.sent.some((s) => s.path === `${P}/stock-adjustments`)).toBe(false);
    fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "Damaged" } });
    fireEvent.click(screen.getByRole("button", { name: "Remove from stock" }));
    expect(await screen.findByText("Removed 2 NOS.")).toBeInTheDocument();
    expect(server.sent.find((s) => s.path === `${P}/stock-adjustments`)!.body).toEqual({ quantity: "-2", occurred_on: todayIst(), reason: "Damaged" });
    expect(await screen.findByText("−2.000 NOS")).toBeInTheDocument();
    server.reply(`POST ${B}/stock-movements/m-2/reversals`, { status: 201, body: move({ id: "m-3", kind: "reversal", quantity: "2.000", reverses_id: "m-2", reason: "Entered by mistake" }) });
    fireEvent.click(screen.getByRole("button", { name: /^Undo removed by hand/ }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, undo" }));
    await waitFor(() => expect(server.sent.some((s) => s.path === `${B}/stock-movements/m-2/reversals`)).toBe(true));
    expect(server.sent.find((s) => s.path === `${B}/stock-movements/m-2/reversals`)!.body).toEqual({ reason: "Entered by mistake" });
  });

  it("shows the history but no form to a role that can only read the catalog", async () => {
    server.reply(`${P}/stock`, { status: 200, body: line({ on_hand: "40.000", no_stock: false, has_opening: true }) });
    server.reply(`${P}/stock-movements`, { status: 200, body: { items: [move()], has_more: false } });
    open("ca");
    expect(await screen.findByText("+40.000 NOS")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Add stock" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Undo/ })).toBeNull();
  });

  it("shows no stock section while the business doesn't track stock (#800)", async () => {
    open("owner", false);
    expect(await screen.findByRole("heading", { name: "Neem soap" })).toBeInTheDocument();
    await waitFor(() => expect(server.sent.some((s) => s.path === `${B}/profile`)).toBe(true));
    expect(screen.queryByRole("heading", { name: "In stock now" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Stock history" })).toBeNull();
    expect(server.sent.filter((s) => s.path.startsWith(`${P}/stock`)).map((s) => s.path)).toEqual([]);
  });

  it("checks the entry before sending and names each kind of movement", () => {
    const base = { mode: "add" as const, quantity: "3", date: "2026-11-18", cost: "", reason: "Other", other: "" };
    expect(stockEntry({ ...base, quantity: "0" }, "2026-11-18")).toMatchObject({ field: "quantity" });
    expect(stockEntry({ ...base, quantity: "1.2345" }, "2026-11-18")).toMatchObject({ field: "quantity" });
    expect(stockEntry({ ...base, date: "2026-11-19" }, "2026-11-18")).toMatchObject({ field: "occurred_on" });
    expect(stockEntry(base, "2026-11-18")).toMatchObject({ field: "reason", problem: "Say why in a few words" });
    expect(stockEntry({ ...base, other: " Found in back room " }, "2026-11-18")).toEqual({ kind: "adjustment", quantity: "3", occurred_on: "2026-11-18", reason: "Found in back room" });
    expect(stockEntry({ ...base, mode: "opening", cost: "1.234" }, "2026-11-18")).toMatchObject({ field: "unit_cost" });
    expect(movementLabel(move({ kind: "sale_out", quantity: "-1.000", is_practice: true }) as never)).toBe("Sold (practice invoice)");
    expect(movementLabel(move({ kind: "adjustment", quantity: "5.000" }) as never)).toBe("Added by hand");
    expect(movementLabel(move({ kind: "adjustment", quantity: "5.000", reason: "Opening stock (stock turned on again)" }) as never)).toBe("Added by hand");
    expect(movementLabel(move({ kind: "adjustment", quantity: "5.000", is_opening: true }) as never)).toBe("Opening stock");
  });
});
