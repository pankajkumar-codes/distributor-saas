import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { blankForm, draftIn, formOf, newLine } from "../../src/screens/invoices/draftForm";
import { fakeApi } from "./fakeApi";

vi.mock("../../src/features", () => ({ FEATURES: { invoicing: true } })); // R1 ships with it off

const REFRESH = "/api/v1/auth/refresh";
const ME = "/api/v1/me/businesses";
const STATES = "/api/v1/refdata/state-codes";
const DRAFTS = "/api/v1/b/b-1/drafts";
const ONE = `${DRAFTS}/d-1`;
const mine = (role: string) => ({ status: 200, body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: null, role }] } });
const states = { status: 200, body: { on: "2026-11-09", states: [{ code: "19", name: "West Bengal" }, { code: "27", name: "Maharashtra" }] } };

const computation = (over: Record<string, unknown> = {}) => ({
  computed_pos: "19", pos_state_code: "19", is_inter_state: false, supply_class: "B2B", lines: [], gross_total: "1000.00", line_discount_total: "0.00",
  invoice_discount: "0.00", charges_total: "0.00", taxable_total: "1000.00", cgst_total: "90.00", sgst_total: "90.00", utgst: false, igst_total: "0.00",
  round_off: "0.00", doc_total: "1180.00", amount_in_words: "Rupees One Thousand One Hundred Eighty only", rounding_mode: "nearest_rupee", method_version: "1",
  blocks: [], warnings: [], ...over,
}); // fmt: skip
const draft = (over: Record<string, unknown> = {}) => ({
  id: "d-1", kind: "invoice", version: 1, customer_id: "c-1", cash_buyer: null, bill_to: { name: "Sharma Traders" }, ship_to: null, doc_date: null,
  invoice_discount: "0.00", charges: [], eway: null, customer_collects: false, ship_to_third_party: false, pos_override: null, pos_override_reason: null,
  lines: [{ id: "l-1", line_no: 1, product_id: "p-1", quantity: "10", unit_price: "100.00", discount_kind: null, discount_value: null }],
  total: "1180.00", ready: true, computed_at: "2026-11-09T10:00:00Z", created_at: "2026-11-09T10:00:00Z", updated_at: "2026-11-09T10:00:00Z", computation: null, ...over,
}); // fmt: skip
const product = { id: "p-1", name: "Aloe Vera Gel 200 ml", hsn: "3304", code: "AVG", sale_rate: "120.00", status: "active", version: 1, warnings: [] };
const customer = { id: "c-1", name: "Sharma Traders", gstin: "19AAAAA0000A1Z5", status: "active", version: 1, warnings: [] };

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
  server.reply(ME, mine("owner"));
  server.reply(STATES, states);
});
afterEach(() => vi.unstubAllGlobals());

const open = (path: string) => {
  window.history.replaceState(null, "", path);
  render(<App />);
};
const sent = (path: string, method: string) => server.sent.filter((s) => s.path === path && s.method === method);

describe("round off on the new invoice screen (#782)", () => {
  it.each([["-0.49", "-₹0.49"], ["0.50", "+₹0.50"]])("shows %s with its sign above the total", async (round_off, shown) => {
    server.reply(ONE, { status: 200, body: draft({ computation: computation({ round_off }) }) });
    open("/b/b-1/invoices/d-1");
    expect((await screen.findByText("Round off")).parentElement).toHaveTextContent(shown);
  });
});

describe("a product with no HSN used on an invoice", () => {
  it("links the check to the product, which offers the way back to the invoice", async () => {
    server.reply("/api/v1/b/b-1/products/p-1", { status: 200, body: { ...product, hsn: null, uqc: "NOS", barcode: null, tax_category: "taxable", has_cess: false, in_use: true, rate_on: null, rate_changed_within_warning_window: false, rates: [] } });
    server.reply("/api/v1/b/b-1/units", { status: 200, body: [] });
    const block = { code: "hsn_missing", fix: "Add the product's HSN code.", field: "lines[0].product_id", line_no: 1 };
    server.reply(ONE, { status: 200, body: draft({ computation: computation({ blocks: [block] }) }) });
    open("/b/b-1/invoices/d-1");
    const link = await screen.findByRole("link", { name: "Open the product" });
    expect(link).toHaveAttribute("href", "/b/b-1/products/p-1");
    fireEvent.click(link);
    expect(window.location.pathname).toBe("/b/b-1/products/p-1");
    expect(await screen.findByRole("link", { name: "Back to your invoice" })).toHaveAttribute("href", "/b/b-1/invoices/d-1");
  });
});

describe("coming back from the product after fixing its HSN", () => {
  it("shows the draft's fresh checks, so Create is enabled again with nothing else to do", async () => {
    server.reply("/api/v1/b/b-1/products/p-1", { status: 200, body: { ...product, hsn: null, uqc: "NOS", barcode: null, tax_category: "taxable", has_cess: false, in_use: true, rate_on: null, rate_changed_within_warning_window: false, rates: [] } });
    server.reply("/api/v1/b/b-1/units", { status: 200, body: [] });
    const block = { code: "hsn_missing", fix: "Add the product's HSN code.", field: "lines[0].product_id", line_no: 1 };
    server.reply(ONE, { status: 200, body: draft({ ready: false, computation: computation({ blocks: [block] }) }) }, { status: 200, body: draft({ ready: true, computation: computation() }) });
    open("/b/b-1/invoices/d-1");
    fireEvent.click(await screen.findByRole("link", { name: "Open the product" }));
    await waitFor(() => expect(window.location.pathname).toBe("/b/b-1/products/p-1"));
    window.history.back();
    await waitFor(() => expect(window.location.pathname).toBe("/b/b-1/invoices/d-1"));
    await waitFor(() => expect(screen.queryByText(/Add the product's HSN code/)).toBeNull());
    // The check text can go a render before the button is enabled (the draft read is still settling): wait for both.
    await waitFor(() => expect(screen.getByRole("button", { name: "Create practice invoice" })).toBeEnabled());
    expect(screen.queryByText(/Fix the checks above/)).toBeNull();
  });
});

describe("a blocked Create", () => {
  it("lists the checks once, without a second generic banner", async () => {
    const block = { code: "hsn_missing", fix: "Add the product's HSN code.", field: "lines[0].product_id", line_no: 1 };
    server.reply("/api/v1/b/b-1/products/p-1", { status: 200, body: product });
    server.reply(ONE, { status: 200, body: draft({ ready: true, computation: computation({ blocks: [block] }) }) });
    server.reply(`${ONE}/finalize`, { status: 422, body: { error: { code: "finalize_blocked", message: "Fix these before finalizing.", blocks: [block] } } });
    open("/b/b-1/invoices/d-1");
    fireEvent.click(await screen.findByRole("button", { name: "Create practice invoice" }));
    await waitFor(() => expect(sent(`${ONE}/finalize`, "POST")).toHaveLength(1));
    expect(screen.queryByText("Fix these before finalizing.")).toBeNull();
    expect(screen.getAllByText(/Add the product's HSN code/)[0]).toBeInTheDocument();
    expect(screen.queryAllByRole("alert").filter((a) => /Add the product's HSN code/.test(a.textContent ?? ""))).toHaveLength(0); // on the line and in the status, no extra banner
  });
});

describe("fixing a missing HSN on the invoice itself", () => {
  const P1 = "/api/v1/b/b-1/products/p-1";
  const noHsn = { ...product, hsn: null, uqc: "NOS", barcode: null, tax_category: "taxable", has_cess: false, in_use: true, rate_on: null, rate_changed_within_warning_window: false, rates: [] };
  const block = { code: "hsn_missing", fix: "Add the product's HSN code.", field: "lines[0].product_id", line_no: 1 };
  const blocked = () => draft({ ready: false, computation: computation({ blocks: [block] }) });

  it("saves the HSN to the product, then the server's fresh check clears and Create is enabled", async () => {
    server.reply(P1, { status: 200, body: noHsn });
    server.reply(`PATCH ${P1}`, { status: 200, body: { ...noHsn, hsn: "3304", version: 2 } });
    server.reply(ONE, { status: 200, body: blocked() }, { status: 200, body: draft({ computation: computation() }) });
    open("/b/b-1/invoices/d-1");
    const box = await screen.findByLabelText("HSN for Aloe Vera Gel 200 ml");
    expect(screen.getByRole("button", { name: "Create practice invoice" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Save HSN" })).toBeDisabled(); // nothing typed yet
    fireEvent.change(box, { target: { value: "3304" } });
    fireEvent.click(screen.getByRole("button", { name: "Save HSN" }));
    await waitFor(() => expect(screen.queryByLabelText("HSN for Aloe Vera Gel 200 ml")).toBeNull());
    const [patch] = sent(P1, "PATCH");
    expect(patch.body).toEqual({ hsn: "3304" });
    expect(patch.headers.get("If-Match")).toBe("1");
    expect(screen.queryByText("Add the product's HSN code.")).toBeNull();
    expect(screen.getByRole("button", { name: "Create practice invoice" })).toBeEnabled();
  });

  it("after a stale save and the re-read, saves the HSN against the newer version (#418)", async () => {
    server.reply(P1, { status: 200, body: noHsn }, { status: 200, body: { ...noHsn, version: 2 } });
    server.reply(
      `PATCH ${P1}`,
      { status: 409, body: { error: { code: "stale_record", message: "Someone changed this product" } } },
      { status: 200, body: { ...noHsn, hsn: "3304", version: 3 } },
    );
    server.reply(ONE, { status: 200, body: blocked() });
    open("/b/b-1/invoices/d-1");
    fireEvent.change(await screen.findByLabelText("HSN for Aloe Vera Gel 200 ml"), { target: { value: "3304" } });
    fireEvent.click(screen.getByRole("button", { name: "Save HSN" }));
    expect(await screen.findByText(/It has been reloaded: press Save HSN again/)).toBeInTheDocument();
    await waitFor(() => expect(sent(P1, "GET")).toHaveLength(2));
    server.reply(ONE, { status: 200, body: draft({ computation: computation() }) }); // the stale answer re-reads the product
    await waitFor(() => expect(screen.getByRole("button", { name: "Save HSN" })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: "Save HSN" }));
    await waitFor(() => expect(screen.queryByLabelText("HSN for Aloe Vera Gel 200 ml")).toBeNull());
    const [first, second] = sent(P1, "PATCH");
    expect(first.headers.get("If-Match")).toBe("1");
    expect(second.headers.get("If-Match")).toBe("2");
  });

  it("refuses an HSN that is not digits without asking the server", async () => {
    server.reply(P1, { status: 200, body: noHsn });
    server.reply(ONE, { status: 200, body: blocked() });
    open("/b/b-1/invoices/d-1");
    fireEvent.change(await screen.findByLabelText("HSN for Aloe Vera Gel 200 ml"), { target: { value: "33 04" } });
    fireEvent.click(screen.getByRole("button", { name: "Save HSN" }));
    expect(await screen.findByText("That isn't a valid HSN: use digits only, with no spaces")).toBeInTheDocument();
    expect(sent(P1, "PATCH")).toHaveLength(0);
  });

  it("keeps the check when the server still blocks it (e.g. too short) and shows the server's words", async () => {
    server.reply(P1, { status: 200, body: noHsn });
    server.reply(`PATCH ${P1}`, { status: 422, body: { error: { code: "hsn_invalid", message: "too short", fix: "That HSN is too short for this business.", field: "hsn" } } });
    server.reply(ONE, { status: 200, body: blocked() });
    open("/b/b-1/invoices/d-1");
    fireEvent.change(await screen.findByLabelText("HSN for Aloe Vera Gel 200 ml"), { target: { value: "33" } });
    fireEvent.click(screen.getByRole("button", { name: "Save HSN" }));
    expect(await screen.findByText("That HSN is too short for this business.")).toBeInTheDocument();
    expect(screen.getAllByText(/Add the product's HSN code\./).length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "Create practice invoice" })).toBeDisabled();
  });
});

describe("a missing HSN on an invoice to a buyer without a GSTIN (#344)", () => {
  const P1 = "/api/v1/b/b-1/products/p-1";
  const noHsn = { ...product, hsn: null, uqc: "NOS", barcode: null, tax_category: "taxable", has_cess: false, in_use: true, rate_on: null, rate_changed_within_warning_window: false, rates: [] };
  const warning = { code: "hsn_missing_b2c", fix: "This product has no HSN code. This invoice is for a buyer without a GSTIN and your turnover last year was within the small-business limit, so we allow it on the invoice. GSTR-1 Table 12 needs at least 4 HSN digits for every sale, so add the HSN to the product before you file GSTR-1.", field: "lines.0.product_id", line_no: 1 };

  it("shows it as a warning, keeps Create enabled and still offers the HSN box", async () => {
    server.reply(P1, { status: 200, body: noHsn });
    server.reply(ONE, { status: 200, body: draft({ ready: true, computation: computation({ warnings: [warning] }) }) });
    open("/b/b-1/invoices/d-1");
    expect((await screen.findAllByText(/so we allow it on the invoice\. GSTR-1 Table 12 needs/))[0]).toBeInTheDocument();
    expect(screen.getByText("Please check:")).toBeInTheDocument();
    expect(screen.queryByText(/to fix:/)).toBeNull();
    expect(screen.getByRole("button", { name: "Create practice invoice" })).toBeEnabled();
    expect(screen.getByLabelText("HSN for Aloe Vera Gel 200 ml")).toBeInTheDocument();
  });
});

describe("a check that needs last year's turnover band", () => {
  it("links to the band field on Business setup, remembering which invoice to come back to", async () => {
    server.reply("/api/v1/b/b-1/products/p-1", { status: 200, body: product });
    const block = { code: "hsn_needs_turnover_band", fix: "Tell us last year's turnover band (FY 2025-26) to use 4-digit HSN codes. Until then, HSN codes need at least 6 digits.", field: "business.turnover_band", line_no: 1 };
    server.reply(ONE, { status: 200, body: draft({ computation: computation({ blocks: [block] }) }) });
    open("/b/b-1/invoices/d-1");
    const link = await screen.findByRole("link", { name: "Set last year's turnover band" });
    expect(link).toHaveAttribute("href", "/b/b-1/settings#last-year-band");
    fireEvent.click(link);
    expect(window.location.pathname).toBe("/b/b-1/settings");
    expect(window.history.state?.usr?.backTo).toBe("/b/b-1/invoices/d-1");
  });

  it("shows the server's fresh checks when the user comes back, so Finalize is no longer held", async () => {
    server.reply("/api/v1/b/b-1/products/p-1", { status: 200, body: product });
    const block = { code: "hsn_needs_turnover_band", fix: "Tell us last year's turnover band (FY 2025-26) to use 4-digit HSN codes.", field: "business.turnover_band", line_no: 1 };
    server.reply(ONE, { status: 200, body: draft({ computation: computation({ blocks: [block] }) }) }, { status: 200, body: draft({ computation: computation() }) });
    open("/b/b-1/invoices/d-1");
    fireEvent.click(await screen.findByRole("link", { name: "Set last year's turnover band" }));
    await waitFor(() => expect(window.location.pathname).toBe("/b/b-1/settings"));
    window.history.back();
    await waitFor(() => expect(window.location.pathname).toBe("/b/b-1/invoices/d-1"));
    await waitFor(() => expect(screen.queryByText(/Tell us last year's turnover band/)).toBeNull());
    expect(screen.getByRole("button", { name: "Create practice invoice" })).toBeEnabled();
  });

  it("does not offer to leave while there are unsaved edits", async () => {
    server.reply("/api/v1/b/b-1/products/p-1", { status: 200, body: product });
    const block = { code: "hsn_needs_turnover_band", fix: "Tell us last year's turnover band (FY 2025-26) to use 4-digit HSN codes.", field: "business.turnover_band", line_no: 1 };
    server.reply(ONE, { status: 200, body: draft({ computation: computation({ blocks: [block] }) }) });
    open("/b/b-1/invoices/d-1");
    await screen.findByRole("link", { name: "Set last year's turnover band" });
    fireEvent.change(screen.getByLabelText(/^Quantity of /), { target: { value: "11" } });
    expect(screen.queryByRole("link", { name: "Set last year's turnover band" })).toBeNull();
    expect(screen.getByText(/Save your changes first/)).toBeInTheDocument();
  });
});

describe("a check that says the business's own details are missing", () => {
  it("links to Business setup and shows one plain line under Finalize", async () => {
    server.reply("/api/v1/b/b-1/products/p-1", { status: 200, body: product });
    const block = { code: "business_not_ready", fix: "Your business's GSTIN is missing.", field: "business" };
    server.reply(ONE, { status: 200, body: draft({ ready: false, computation: computation({ blocks: [block] }) }) });
    open("/b/b-1/invoices/d-1");
    expect((await screen.findAllByText(/Your business's GSTIN is missing/))[0]).toBeInTheDocument();
    const link = screen.getByRole("link", { name: "Open Business setup" });
    expect(link).toHaveAttribute("href", "/b/b-1/settings");
    expect(screen.getByText("1 to fix:")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create practice invoice" })).toBeDisabled();
    expect(screen.queryByText(/After Save draft/)).toBeNull();
  });
});

describe("a cash sale without the buyer's state", () => {
  it("says to choose the state beside the field and sends nothing", async () => {
    server.reply("/api/v1/b/b-1/products/p-1", { status: 200, body: product });
    open("/b/b-1/invoices/new");
    fireEvent.click(await screen.findByLabelText("Cash sale"));
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    expect(await screen.findByText("Choose the buyer's state for a cash sale.")).toBeInTheDocument();
    expect(sent(DRAFTS, "POST")).toHaveLength(0);
    expect(screen.getByLabelText("Buyer's state")).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByText("Choose the buyer's state for a cash sale.")).toHaveAttribute("role", "alert");
    expect(document.activeElement).toBe(screen.getByLabelText("Buyer's state")); // focus goes to the field to fix
  });
});

describe("the draft invoice form", () => {
  it("creates a draft once, with the picked customer and product, and shows the server's totals and checks", async () => {
    server.reply("/api/v1/b/b-1/customers", { status: 200, body: { items: [customer], has_more: false } });
    server.reply("/api/v1/b/b-1/products", { status: 200, body: { items: [product], has_more: false } });
    server.reply("/api/v1/b/b-1/products/p-1", { status: 200, body: product });
    server.reply(DRAFTS, { status: 503 }, { status: 201, body: draft({ computation: computation({ blocks: [{ code: "hsn_short", fix: "Add a 6-digit HSN", field: "lines", line_no: 1 }], warnings: [{ code: "rate_changed_recently", fix: "The GST rate changed recently", field: null, line_no: null }] }) }) });
    open("/b/b-1/invoices/new");
    fireEvent.change(await screen.findByLabelText("Find a customer"), { target: { value: "sharma" } });
    fireEvent.click(await screen.findByRole("button", { name: /Sharma Traders.*19AAAAA0000A1Z5/ }, { timeout: 3000 }));
    fireEvent.change(screen.getByLabelText("Add a product"), { target: { value: "aloe" } });
    fireEvent.click(await screen.findByRole("checkbox", { name: /Aloe Vera Gel 200 ml.*HSN 3304/ }, { timeout: 3000 }));
    fireEvent.change(screen.getByLabelText(/^Quantity of /), { target: { value: " 10 " } });
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    expect(await screen.findByText(/Something went wrong on our side/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    expect(await screen.findByText("Line 1: Add a 6-digit HSN")).toBeInTheDocument(); // the status line
    expect(screen.getByRole("cell", { name: /Add a 6-digit HSN/ })).toBeInTheDocument(); // and under the line
    expect(screen.getByText("The GST rate changed recently")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Invoice preview" })).toHaveTextContent("₹1,180.00");
    const [first, second] = sent(DRAFTS, "POST");
    expect(second.headers.get("Idempotency-Key")).toBe(first.headers.get("Idempotency-Key"));
    expect(second.body).toMatchObject({ kind: "invoice", customer_id: "c-1", cash_buyer: null, ship_to: null, doc_date: null, lines: [{ product_id: "p-1", quantity: "10", unit_price: null, discount_kind: null }] });
    expect(await screen.findByRole("heading", { name: "Draft invoice" })).toBeInTheDocument();
    // The blank rate came back filled in by the server; the form shows it, so it is not "changed" and Finalize can be used.
    expect(screen.getByLabelText("Rate of Aloe Vera Gel 200 ml, excluding GST")).toHaveValue("100.00");
    expect(screen.getByRole("button", { name: "Save draft" })).toBeDisabled();
  });

  it("starts a fresh create key when the server says the key belonged to a different request", async () => {
    server.reply("/api/v1/b/b-1/customers", { status: 200, body: { items: [customer], has_more: false } });
    server.reply("/api/v1/b/b-1/products", { status: 200, body: { items: [product], has_more: false } });
    server.reply("/api/v1/b/b-1/products/p-1", { status: 200, body: product });
    const mismatch = { status: 409, body: { error: { code: "idempotency_mismatch", message: "This Idempotency-Key was already used for a different request" } } };
    server.reply(DRAFTS, mismatch, { status: 201, body: draft({ computation: computation() }) });
    open("/b/b-1/invoices/new");
    fireEvent.change(await screen.findByLabelText("Find a customer"), { target: { value: "sharma" } });
    fireEvent.click(await screen.findByRole("button", { name: /Sharma Traders.*19AAAAA0000A1Z5/ }, { timeout: 3000 }));
    fireEvent.change(screen.getByLabelText("Add a product"), { target: { value: "aloe" } });
    fireEvent.click(await screen.findByRole("checkbox", { name: /Aloe Vera Gel 200 ml.*HSN 3304/ }, { timeout: 3000 }));
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    await screen.findByRole("alert");
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    expect(await screen.findByRole("heading", { name: "Draft invoice" })).toBeInTheDocument();
    const [first, second] = sent(DRAFTS, "POST");
    expect(second.headers.get("Idempotency-Key")).not.toBe(first.headers.get("Idempotency-Key"));
  });

  it("saves a change with the version it opened, and offers their version on a stale save", async () => {
    // GET, then the save (409), then the re-read: the fake answers per path, in order.
    server.reply(
      ONE,
      { status: 200, body: draft() },
      { status: 409, body: { error: { code: "stale_record", message: "stale" } } },
      { status: 200, body: draft({ version: 3, invoice_discount: "5.00" }) },
      { status: 200, body: draft({ version: 4, invoice_discount: "5.00" }) },
    );
    server.reply("/api/v1/b/b-1/products/p-1", { status: 200, body: product });
    open("/b/b-1/invoices/d-1");
    expect(await screen.findByRole("region", { name: "Customer" })).toHaveTextContent("Sharma Traders");
    expect(screen.getByText(/Total as last saved:/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/^Quantity of /), { target: { value: "12" } });
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    expect(await screen.findByText(/Someone saved this draft after you opened it/)).toBeInTheDocument();
    expect(sent(ONE, "PUT")[0].headers.get("If-Match")).toBe("1");
    fireEvent.click(screen.getByRole("button", { name: "Load their version" }));
    await waitFor(() => expect(screen.queryByText(/Someone saved this draft/)).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: "Delivery, place of supply, invoice discount" }));
    expect(await screen.findByDisplayValue("5.00")).toBeInTheDocument();
    expect(screen.queryByText(/Someone saved this draft/)).toBeNull();
    // The next save is against their version (#418).
    fireEvent.change(screen.getByLabelText(/^Quantity of /), { target: { value: "13" } });
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    await waitFor(() => expect(sent(ONE, "PUT")).toHaveLength(2));
    expect(sent(ONE, "PUT")[1].headers.get("If-Match")).toBe("3");
  });

  it("previews only the saved draft, and links the PDF once it is ready", async () => {
    server.reply(ONE, { status: 200, body: draft() });
    server.reply("/api/v1/b/b-1/products/p-1", { status: 200, body: product });
    server.reply(`${ONE}/preview`, { status: 202, body: { job_id: "j-1", draft_version: 1 } });
    server.reply(`${ONE}/preview/j-1`, { status: 200, body: { status: "ready", url: "https://files.example/p.pdf" } });
    open("/b/b-1/invoices/d-1");
    await screen.findByRole("region", { name: "Customer" });
    fireEvent.change(screen.getByLabelText(/^Quantity of /), { target: { value: "11" } });
    expect(screen.getByRole("button", { name: "Preview PDF" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/^Quantity of /), { target: { value: "10" } });
    fireEvent.click(screen.getByRole("button", { name: "Preview PDF" }));
    const link = await screen.findByRole("link", { name: "Open the preview (PDF)" });
    expect(link).toHaveAttribute("href", "https://files.example/p.pdf");
    expect(screen.getByText("Draft, not a tax invoice.")).toBeInTheDocument();
  });

  describe("the preview states", () => {
    const PREVIEW = `${ONE}/preview`;
    const opened = async () => {
      server.reply(ONE, { status: 200, body: draft() });
      server.reply("/api/v1/b/b-1/products/p-1", { status: 200, body: product });
      open("/b/b-1/invoices/d-1");
      await screen.findByRole("region", { name: "Customer" });
    };
    const press = () => fireEvent.click(screen.getByRole("button", { name: "Preview PDF" }));
    const started = { status: 202, body: { job_id: "j-1", draft_version: 1 } };
    const gone = { status: 401, body: { error: { code: "session_invalid", message: "Sign in" } } };

    it("starts with only the button", async () => {
      await opened();
      expect(screen.getByRole("button", { name: "Preview PDF" })).toBeEnabled();
      expect(screen.queryByText("Preparing the preview…")).toBeNull();
      expect(screen.queryByRole("link", { name: "Open the preview (PDF)" })).toBeNull();
    });

    it("offers its own Try again when the render failed, and looks again", async () => {
      await opened();
      server.reply(PREVIEW, started, started);
      server.reply(`${PREVIEW}/j-1`, { status: 200, body: { status: "failed" } }, { status: 200, body: { status: "ready", url: "https://files.example/p.pdf" } });
      press();
      expect(await screen.findByText(/The preview could not be made/)).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Try again" }));
      expect(await screen.findByRole("link", { name: "Open the preview (PDF)" })).toHaveAttribute("href", "https://files.example/p.pdf");
      expect(sent(PREVIEW, "POST")).toHaveLength(2);
    });

    it("explains in practice terms what Create does", async () => {
      await opened();
      expect(screen.getByText(/Practice invoices get a PR- number, are not for your customers and never go into GST filing/)).toBeInTheDocument();
      expect(screen.queryByText(/Gives the invoice its number/)).toBeNull();
    });

    it("refreshes an expired token during polling and carries on to the link", async () => {
      await opened();
      server.reply(PREVIEW, started);
      server.reply(`${PREVIEW}/j-1`, { status: 200, body: { status: "queued" } }, gone, { status: 200, body: { status: "ready", url: "https://files.example/p.pdf" } });
      server.reply(REFRESH, { status: 200, body: { access_token: "t2", expires_in: 3600 } });
      press();
      expect(await screen.findByText("Preparing the preview…")).toBeInTheDocument();
      expect(await screen.findByRole("link", { name: "Open the preview (PDF)" }, { timeout: 6000 })).toHaveAttribute("href", "https://files.example/p.pdf");
      expect(window.location.pathname).toBe("/b/b-1/invoices/d-1");
    });

    it("says the session ended, keeps the draft on screen, and signs in again back to the same draft", async () => {
      await opened();
      server.reply(PREVIEW, started);
      server.reply(`${PREVIEW}/j-1`, gone);
      server.reply(REFRESH, { status: 503 }); // the refresh could not settle it: the 401 stays
      press();
      expect(await screen.findByText(/Your session has ended\. Your draft is saved\./)).toBeInTheDocument();
      expect(screen.queryByText("Preparing the preview…")).toBeNull();
      expect(screen.getByRole("region", { name: "Customer" })).toHaveTextContent("Sharma Traders");
      fireEvent.click(screen.getByRole("button", { name: "Sign in again" }));
      await waitFor(() => expect(window.location.pathname).toBe("/signin"));
      expect(window.location.search).toBe(`?next=${encodeURIComponent("/b/b-1/invoices/d-1")}`);
    });

    it("shows an error with Try again when the status cannot be read, instead of staying on Preparing", async () => {
      await opened();
      server.reply(PREVIEW, started, started);
      server.reply(`${PREVIEW}/j-1`, { status: 503 }, { status: 503 }, { status: 503 }, { status: 200, body: { status: "ready", url: "https://files.example/p.pdf" } });
      press();
      expect(await screen.findByText(/Something went wrong on our side/, undefined, { timeout: 6000 })).toBeInTheDocument();
      expect(screen.queryByText("Preparing the preview…")).toBeNull();
      fireEvent.click(screen.getByRole("button", { name: "Try again" }));
      expect(await screen.findByRole("link", { name: "Open the preview (PDF)" })).toBeInTheDocument();
    });

    it("after 30 seconds of preparing says it is slow, and Try again looks again", async () => {
      await opened();
      vi.useFakeTimers({ shouldAdvanceTime: true });
      try {
        server.reply(PREVIEW, started, started);
        server.reply(`${PREVIEW}/j-1`, ...Array.from({ length: 40 }, () => ({ status: 200, body: { status: "rendering" } }))); // the job never finishes
        press();
        expect(await screen.findByText("Preparing the preview…")).toBeInTheDocument();
        await act(async () => {
          vi.advanceTimersByTime(29_000);
        });
        expect(screen.queryByText(/taking longer than usual/)).toBeNull();
        await act(async () => {
          vi.advanceTimersByTime(2_000);
        });
        expect(screen.getByText(/taking longer than usual/)).toBeInTheDocument();
        expect(screen.queryByText("Preparing the preview…")).toBeNull();
        const looks = () => server.sent.filter((x) => x.path === `${PREVIEW}/j-1`).length;
        const before = looks();
        fireEvent.click(screen.getByRole("button", { name: "Try again" }));
        await waitFor(() => expect(looks()).toBeGreaterThan(before));
        expect(sent(PREVIEW, "POST")).toHaveLength(2); // asked again for the same saved version
        expect(screen.queryByText(/taking longer than usual/)).toBeNull(); // and the 30 seconds start over
        expect(screen.getByText("Preparing the preview…")).toBeInTheDocument();
      } finally {
        vi.useRealTimers();
      }
    });
  });

  it("after a save, a customer draft whose server-filled ship-to is the customer's own address is not dirty", async () => {
    const filled = { line1: "12 MG Road", line2: null, city: "Kolkata", pin: "700001", state_code: "19" }; // no "name": the server's copy
    server.reply(ONE, { status: 200, body: draft({ ship_to: filled, computation: computation() }) });
    server.reply("/api/v1/b/b-1/products/p-1", { status: 200, body: product });
    server.reply(`${ONE}/preview`, { status: 202, body: { job_id: "j-1", draft_version: 1 } });
    server.reply(`${ONE}/preview/j-1`, { status: 200, body: { status: "queued" } });
    open("/b/b-1/invoices/d-1");
    await screen.findByRole("region", { name: "Customer" });
    fireEvent.click(screen.getByRole("button", { name: "Delivery, place of supply, invoice discount" }));
    expect(screen.getByLabelText("Ship to a different address")).not.toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.getByRole("button", { name: "Save draft" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Preview PDF" })).toBeEnabled();
    fireEvent.click(screen.getByRole("button", { name: "Preview PDF" }));
    expect(await screen.findByText("Preparing the preview…")).toBeInTheDocument();
  });

  it("opens an address the user entered as a different ship-to, with its third-party flag", async () => {
    const own = { name: "Depot", line1: "9 Dock Rd", line2: null, city: "Pune", pin: "411001", state_code: "27" };
    server.reply(ONE, { status: 200, body: draft({ ship_to: own, ship_to_third_party: true }) });
    server.reply("/api/v1/b/b-1/products/p-1", { status: 200, body: product });
    open("/b/b-1/invoices/d-1");
    await screen.findByRole("region", { name: "Customer" });
    fireEvent.click(screen.getByRole("button", { name: "Delivery, place of supply, invoice discount" }));
    expect(screen.getByLabelText("Ship to a different address")).toBeChecked();
    expect(screen.getByLabelText("Ship-to name")).toHaveValue("Depot");
    expect(screen.getByLabelText(/Goods go to a third party/)).toBeChecked();
  });

  it("offers no third-party box on a cash sale", async () => {
    open("/b/b-1/invoices/new");
    fireEvent.click(await screen.findByLabelText("Cash sale"));
    fireEvent.click(screen.getByRole("button", { name: "Delivery, place of supply, invoice discount" }));
    fireEvent.click(screen.getByLabelText("Ship to a different address"));
    expect(screen.queryByLabelText(/Goods go to a third party/)).toBeNull();
  });

  it("is not there for a role that can't create documents", async () => {
    server = fakeApi();
    server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
    server.reply(ME, mine("ca"));
    server.reply(STATES, states);
    open("/b/b-1/invoices/new");
    expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Find a customer")).toBeNull();
  });
});

describe("the form's body", () => {
  it("sends a cash buyer without a customer, and no ship-to when the customer collects", () => {
    const f = { ...blankForm(), buyer: "cash" as const, customer_id: "c-1", cash_state: "27", cash_name: " ", ship_different: true, customer_collects: true, third_party: true };
    expect(draftIn({ ...f, lines: [{ ...newLine(), product_id: "p-1", quantity: " 2 ", discount_kind: "percent", discount_value: "5" }] })).toMatchObject({
      customer_id: null,
      cash_buyer: { state_code: "27", name: null, address: null },
      ship_to: null,
      ship_to_third_party: false,
      customer_collects: true,
      lines: [{ product_id: "p-1", quantity: "2", unit_price: null, discount_kind: "percent", discount_value: "5" }],
    });
  });

  it("drops a ticked third-party flag when the buyer becomes a cash sale", () => {
    const f = { ...blankForm(), buyer: "cash" as const, cash_state: "27", ship_different: true, third_party: true, ship: { ...blankForm().ship, state_code: "27" } };
    expect(draftIn(f)).toMatchObject({ ship_to_third_party: false });
  });

  it("sends the place-of-supply reason only with an override, and reopens a saved draft as the form it was", () => {
    expect(draftIn({ ...blankForm(), pos_reason: "stray" })).toMatchObject({ pos_override: null, pos_override_reason: null });
    const f = formOf(draft({ pos_override: "27", pos_override_reason: "Delivered in Pune" }) as never, { "p-1": "Gel" });
    expect(f).toMatchObject({ buyer: "customer", customer_name: "Sharma Traders", pos_override: "27", pos_reason: "Delivered in Pune" });
    expect(f.lines[0]).toMatchObject({ key: "l-1", name: "Gel", quantity: "10", unit_price: "100.00" });
  });

  it("never asks for a business type, and saves a draft without one", async () => {
    server.reply(DRAFTS, { status: 201, body: draft() });
    open("/b/b-1/invoices/new");
    fireEvent.change(await screen.findByLabelText("Invoice date"), { target: { value: "2026-11-09" } });
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    expect(await screen.findByRole("heading", { name: "Draft invoice" })).toBeInTheDocument();
    expect(screen.queryByText(/business type/i)).toBeNull();
    expect(sent("/api/v1/b/b-1/profile", "GET")).toHaveLength(0);
  });

  it("says every invoice is a practice one, and keeps Create off until there is a buyer and an item", async () => {
    open("/b/b-1/invoices/new");
    expect(await screen.findByText(/Practice invoices get a PR- number/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create practice invoice" })).toBeDisabled(); // mocks v16: off until valid
    expect(screen.getByText("2 to fix:")).toBeInTheDocument();
    expect(screen.getByText("Choose a buyer.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save draft" })).toBeEnabled(); // a draft can still be saved
  });
});

describe("live totals while typing (#411)", () => {
  const line = (base: string) => ({ line_no: 1, product_id: "p-1", base, taxes: [] });
  it("asks the server for the figures of the form as typed, without saving, and shows them on the line and the paper", async () => {
    server.reply(ONE, { status: 200, body: draft({ computation: computation({ lines: [line("1000.00")] }) }) });
    server.reply("/api/v1/b/b-1/products/p-1", { status: 200, body: product });
    server.reply(`POST ${DRAFTS}/estimate`, { status: 200, body: computation({ lines: [line("1200.00")], taxable_total: "1200.00", cgst_total: "108.00", sgst_total: "108.00", doc_total: "1416.00" }) });
    open("/b/b-1/invoices/d-1");
    const paper = await screen.findByRole("region", { name: "Invoice preview" });
    await waitFor(() => expect(paper).toHaveTextContent("₹1,180.00"));
    fireEvent.change(screen.getByLabelText(/^Quantity of /), { target: { value: "12" } });
    await waitFor(() => expect(paper).toHaveTextContent("₹1,416.00"));
    expect(within(screen.getByRole("region", { name: "Items" })).getByRole("row", { name: /Aloe Vera Gel/ })).toHaveTextContent("₹1,200.00");
    const asked = sent(`${DRAFTS}/estimate`, "POST");
    expect(asked).toHaveLength(1);
    expect(asked[0].body).toMatchObject({ lines: [{ product_id: "p-1", quantity: "12" }] });
    expect(sent(ONE, "PUT")).toHaveLength(0); // nothing is saved
    expect(screen.getByText(/Totals include your changes/)).toBeInTheDocument();
  });

  it("shows a dash while the server can't work the figures out yet", async () => {
    server.reply(ONE, { status: 200, body: draft({ computation: computation({ lines: [line("1000.00")] }) }) });
    server.reply("/api/v1/b/b-1/products/p-1", { status: 200, body: product });
    server.reply(`POST ${DRAFTS}/estimate`, { status: 422, body: { error: { code: "invalid", message: "bad", field: "lines.0.quantity" } } });
    open("/b/b-1/invoices/d-1");
    const paper = await screen.findByRole("region", { name: "Invoice preview" });
    await waitFor(() => expect(paper).toHaveTextContent("₹1,180.00"));
    fireEvent.change(screen.getByLabelText(/^Quantity of /), { target: { value: "1.2.3" } });
    await waitFor(() => expect(sent(`${DRAFTS}/estimate`, "POST")).toHaveLength(1));
    await waitFor(() => expect(paper).not.toHaveTextContent("₹1,180.00"));
    expect(within(screen.getByRole("region", { name: "Items" })).getByRole("row", { name: /Aloe Vera Gel/ })).not.toHaveTextContent(/₹\d/); // the ₹ / % choice stays; no figure
  });
});

describe("line discounts in rupees or percent (#435)", () => {
  const two = [
    { id: "l-1", line_no: 1, product_id: "p-1", quantity: "10", unit_price: "100.00", discount_kind: null, discount_value: null },
    { id: "l-2", line_no: 2, product_id: "p-2", quantity: "5", unit_price: "50.00", discount_kind: null, discount_value: null },
  ];
  const openTwo = async () => {
    server.reply(ONE, { status: 200, body: draft({ lines: two, computation: computation() }) });
    server.reply("/api/v1/b/b-1/products/p-1", { status: 200, body: product });
    server.reply("/api/v1/b/b-1/products/p-2", { status: 200, body: { ...product, id: "p-2", name: "Neem Soap 75 g", code: "NS" } });
    server.reply(`POST ${DRAFTS}/estimate`, { status: 200, body: computation() });
    open("/b/b-1/invoices/d-1");
    await screen.findByLabelText("Discount on Aloe Vera Gel 200 ml: rupees or percent");
  };
  const lastEstimate = () => sent(`${DRAFTS}/estimate`, "POST").at(-1)?.body as unknown as { lines: Record<string, unknown>[] };

  it("takes a percent or an amount on each line, keeping the choice while the box is blank", async () => {
    await openTwo();
    const kind = screen.getByLabelText("Discount on Aloe Vera Gel 200 ml: rupees or percent");
    expect(kind).toHaveValue("amount"); // ₹ unless % is picked
    fireEvent.change(kind, { target: { value: "percent" } });
    expect(screen.getByLabelText("Discount on Aloe Vera Gel 200 ml in percent")).toHaveValue(""); // nothing to send yet
    fireEvent.change(screen.getByLabelText("Discount on Aloe Vera Gel 200 ml in percent"), { target: { value: "10" } });
    fireEvent.change(screen.getByLabelText("Discount on Neem Soap 75 g in rupees"), { target: { value: "25" } });
    await waitFor(() =>
      expect(lastEstimate()?.lines).toMatchObject([
        { product_id: "p-1", discount_kind: "percent", discount_value: "10" },
        { product_id: "p-2", discount_kind: "amount", discount_value: "25" },
      ]),
    );
  });

  it("sets the same discount on every line, and a blank one clears them all", async () => {
    await openTwo();
    const every = screen.getByRole("group", { name: "Same discount on every line" });
    expect(within(every).getByLabelText("Discount for every line: rupees or percent")).toHaveValue("percent");
    fireEvent.change(within(every).getByLabelText("Discount for every line in percent"), { target: { value: "5" } });
    fireEvent.click(within(every).getByRole("button", { name: "Apply to all lines" }));
    expect(screen.getByLabelText("Discount on Aloe Vera Gel 200 ml in percent")).toHaveValue("5");
    expect(screen.getByLabelText("Discount on Neem Soap 75 g in percent")).toHaveValue("5");
    await waitFor(() =>
      expect(lastEstimate()?.lines).toMatchObject([
        { discount_kind: "percent", discount_value: "5" },
        { discount_kind: "percent", discount_value: "5" },
      ]),
    );
    fireEvent.change(within(every).getByLabelText("Discount for every line in percent"), { target: { value: "" } });
    fireEvent.keyDown(within(every).getByLabelText("Discount for every line in percent"), { key: "Enter" });
    expect(screen.getByLabelText("Discount on Aloe Vera Gel 200 ml in percent")).toHaveValue("");
    expect(sent(ONE, "PUT")).toHaveLength(0); // Enter applied the discount; it did not save or create
  });

  it("shows no every-line setting for a single line", async () => {
    server.reply(ONE, { status: 200, body: draft() });
    server.reply("/api/v1/b/b-1/products/p-1", { status: 200, body: product });
    open("/b/b-1/invoices/d-1");
    await screen.findByLabelText("Discount on Aloe Vera Gel 200 ml: rupees or percent");
    expect(screen.queryByRole("group", { name: "Same discount on every line" })).toBeNull();
  });

  it("sends no discount for a blank box, whatever its kind", () => {
    const body = draftIn({ ...blankForm(), lines: [{ ...newLine(), product_id: "p-1", discount_kind: "percent", discount_value: " " }, { ...newLine(), product_id: "p-2", discount_kind: "", discount_value: "12" }] });
    expect(body.lines).toMatchObject([
      { discount_kind: null, discount_value: null },
      { discount_kind: "amount", discount_value: "12" },
    ]);
  });
});

describe("a product without an MRP on the invoice (D-107)", () => {
  const P1 = "/api/v1/b/b-1/products/p-1";
  const noMrp = { ...product, uqc: "NOS", barcode: null, mrp: null, rate_from_mrp: null, tax_category: "taxable", has_cess: false, in_use: true, rate_on: { rate: "18", rate_id: "r-1", valid_from: "2025-09-22" }, rate_changed_within_warning_window: false, rates: [] }; // fmt: skip
  const block = { code: "mrp_missing", fix: "Add the product's MRP.", field: "lines.0.product_id", line_no: 1 };

  it("blocks the line, takes the MRP on the invoice, and the line takes the rate the MRP implies", async () => {
    server.reply(P1, { status: 200, body: noMrp });
    server.reply(`PATCH ${P1}`, { status: 200, body: { ...noMrp, mrp: "100.00", rate_from_mrp: "84.75", version: 2 } });
    server.reply(ONE, { status: 200, body: draft({ ready: false, computation: computation({ blocks: [block] }) }) }, { status: 200, body: draft({ ready: true, computation: computation() }) });
    server.reply(`PUT ${ONE}`, { status: 200, body: draft({ version: 2, lines: [{ ...draft().lines[0], unit_price: "84.75" }] }) });
    open("/b/b-1/invoices/d-1");
    expect(await screen.findAllByText(/Add the product's MRP\./)).not.toHaveLength(0);
    expect(screen.getByRole("button", { name: "Create practice invoice" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("MRP per unit, incl. GST, for Aloe Vera Gel 200 ml (₹)"), { target: { value: "100" } });
    fireEvent.click(screen.getByRole("button", { name: "Save MRP" }));
    await waitFor(() => expect(sent(P1, "PATCH")).toHaveLength(1));
    expect(sent(ONE, "PUT")).toHaveLength(0); // the fix is its own form: it does not save the draft too
    expect(sent(P1, "PATCH")[0].body).toEqual({ mrp: "100" });
    expect(sent(P1, "PATCH")[0].headers.get("If-Match")).toBe("1");
    await waitFor(() => expect(screen.getByLabelText("Rate of Aloe Vera Gel 200 ml, excluding GST")).toHaveValue("84.75"));
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    await waitFor(() => expect(sent(ONE, "PUT")).toHaveLength(1));
    expect((sent(ONE, "PUT")[0].body as unknown as { lines: { unit_price: string }[] }).lines[0].unit_price).toBe("84.75");
  });

  it("refuses an MRP that is not an amount, without sending it", async () => {
    server.reply(P1, { status: 200, body: noMrp });
    server.reply(ONE, { status: 200, body: draft({ ready: false, computation: computation({ blocks: [block] }) }) });
    open("/b/b-1/invoices/d-1");
    const box = await screen.findByLabelText("MRP per unit, incl. GST, for Aloe Vera Gel 200 ml (₹)");
    fireEvent.change(box, { target: { value: "1,00" } });
    fireEvent.click(screen.getByRole("button", { name: "Save MRP" }));
    expect(await screen.findByText(/Enter the MRP as a number with up to 2 decimals/)).toBeInTheDocument();
    expect(sent(P1, "PATCH")).toHaveLength(0);
  });

  it("shows the rate the MRP implies as the blank rate's placeholder", async () => {
    server.reply(P1, { status: 200, body: { ...noMrp, mrp: "100.00", rate_from_mrp: "84.75" } });
    server.reply(ONE, { status: 200, body: draft({ lines: [{ ...draft().lines[0], unit_price: "84.75" }] }) });
    open("/b/b-1/invoices/d-1");
    const rate = await screen.findByLabelText("Rate of Aloe Vera Gel 200 ml, excluding GST");
    await waitFor(() => expect(rate).toHaveAttribute("placeholder", "84.75"));
    expect(within(screen.getByRole("region", { name: "Items" })).getByRole("row", { name: /Aloe Vera Gel/ })).toHaveTextContent("₹100.00");
  });
});
