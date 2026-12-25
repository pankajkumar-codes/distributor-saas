import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { resetFormKeysForTests } from "../../src/kit/formKey";
import { fakeApi } from "./fakeApi";

// Credit notes (#456, mocks v17 R.adjust and R.note). Made-up data.
const B = "/api/v1/b/b-1";
const base = {
  fy: "2026-27", gstin: "19ABCDE1234F1Z5", supply_class: "B2B", pos_state_code: "19", is_inter_state: false, customer_id: "c-1", counterparty_name: "Sharma Traders",
  due_date: null, utgst: false, igst_total: "0.00", round_off: "0.00", finalized_at: "2026-11-18T10:00:00Z", is_practice: true,
  buyer: { name: "Sharma Traders", gstin: "19AAAAA0000A1Z5", address: ["12 Market Road"], state: "West Bengal (19)" }, ship_to: null, place_of_supply: "West Bengal (19)",
  pos_basis: "delivery", pos_override_reason: null, gross_total: "1000.00", line_discount_total: "0.00", invoice_discount: "0.00", charges_total: "0.00", charges_label: null,
  cess_total: "0.00", stock_movements: 1, pdf: { status: "none" }, original: null, reason: null, stock_treatment: null, original_document_id: null, reason_code: null,
}; // fmt: skip
const line = (qty: string, taxable: string, tax: string, total: string) => ({
  no: "1", description: "Aloe Vera Gel", hsn: "3304", quantity: qty, uqc: "PCS", unit_price: "100.00", gross: taxable, discount: null, taxable,
  taxes: [{ component: "CGST", rate: "9", amount: tax }, { component: "SGST", rate: "9", amount: tax }], total,
}); // fmt: skip
const invoice = {
  ...base, id: "doc-1", draft_id: "d-1", kind: "invoice", doc_number: "PR-0042", doc_date: "2026-11-18", doc_total: "1180.00", taxable_total: "1000.00",
  cgst_total: "90.00", sgst_total: "90.00", lines: [line("10", "1000.00", "90.00", "1180.00")], amount_in_words: "One thousand one hundred eighty rupees only",
}; // fmt: skip
const note = {
  ...base, id: "cn-1", draft_id: "d-2", kind: "credit_note", doc_number: "PR-CN-0001", doc_date: "2026-11-20", doc_total: "236.00", taxable_total: "200.00",
  cgst_total: "18.00", sgst_total: "18.00", lines: [line("2", "200.00", "18.00", "236.00")], amount_in_words: "Two hundred thirty-six rupees only",
  original: { number: "PR-0042", date: "2026-11-18" }, original_document_id: "doc-1", reason: "Goods returned", reason_code: "goods_returned", stock_treatment: "restock",
}; // fmt: skip
const credit = (notes: unknown[] = [], remainingQty = "10", remaining = "1180.00") => ({
  invoice_id: "doc-1", doc_number: "PR-0042", is_practice: true, last_date: "2027-11-30", remaining_total: remaining, notes, buyer_registered: true,
  reasons: { goods_returned: "Goods returned", value_too_high: "Taxable value or tax charged too high", deficient: "Goods or services deficient" },
  debit_reasons: { value_too_low: "Taxable value charged too low", more_goods: "More goods sent than invoiced" },
  lines: [{ original_line_id: "l-1", line_no: 1, name: "Aloe Vera Gel", hsn: "3304", uqc: "PCS", rate: "18", quantity: "10", remaining_quantity: remainingQty,
    taxable: "1000.00", remaining_taxable: remainingQty === "10" ? "1000.00" : "800.00", remaining_tax: "144.00" }],
}); // fmt: skip

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  resetFormKeysForTests();
  server = fakeApi();
  server.reply("/api/v1/auth/refresh", { status: 200, body: { access_token: "t", expires_in: 3600 } });
  server.reply("/api/v1/me/businesses", { status: 200, body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: null, role: "owner" }] } });
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});
const go = (path: string) => {
  window.history.replaceState(null, "", path);
  render(<App />);
};

describe("a CA reads issued invoices (#522)", () => {
  const asCa = () => {
    server = fakeApi();
    server.reply("/api/v1/auth/refresh", { status: 200, body: { access_token: "t", expires_in: 3600 } });
    server.reply("/api/v1/me/businesses", { status: 200, body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: null, role: "ca" }] } });
  };
  it("opens the list and an invoice read-only: no New invoice, no Adjust invoice", async () => {
    asCa();
    server.reply(`GET ${B}/documents`, { status: 200, body: { documents: [{ id: "doc-1", kind: "invoice", doc_number: "PR-0042", doc_date: "2026-11-18", counterparty_name: "Sharma Traders", doc_total: "1180.00", is_practice: true, cancelled: false }], has_more: false } });
    server.reply(`GET ${B}/documents/doc-1`, { status: 200, body: invoice });
    server.reply(`GET ${B}/documents/doc-1/credit`, { status: 200, body: credit() });
    go("/b/b-1/documents");
    expect(await screen.findByRole("heading", { name: "Issued invoices" })).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "PR-0042" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "New invoice" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Draft invoices" })).not.toBeInTheDocument();
  });

  it("shows one invoice without Adjust invoice", async () => {
    asCa();
    server.reply(`GET ${B}/documents/doc-1`, { status: 200, body: invoice });
    server.reply(`GET ${B}/documents/doc-1/credit`, { status: 200, body: credit() });
    go("/b/b-1/documents/doc-1");
    expect(await screen.findByRole("button", { name: "Download practice PDF" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Adjust invoice" })).not.toBeInTheDocument();
  });
});

describe("round off on an issued document (#782)", () => {
  it.each([
    ["doc-1", { ...invoice, round_off: "-0.49" }, "-₹0.49"],
    ["cn-1", { ...note, round_off: "0.20" }, "+₹0.20"],
  ])("shows how much %s was rounded, with its sign", async (id, body, shown) => {
    server.reply(`GET ${B}/documents/${id}`, { status: 200, body });
    server.reply(`GET ${B}/documents/doc-1/credit`, { status: 200, body: credit() });
    go(`/b/b-1/documents/${id}`);
    expect((await screen.findByText("Round off")).parentElement).toHaveTextContent(shown);
  });
});

describe("credit notes", () => {
  it("offers Adjust invoice on an issued invoice and lists its notes with what is left", async () => {
    server.reply(`GET ${B}/documents/doc-1`, { status: 200, body: invoice });
    server.reply(`GET ${B}/documents/doc-1/credit`, { status: 200, body: credit([{ id: "cn-1", doc_number: "PR-CN-0001", doc_date: "2026-11-20", doc_total: "236.00", is_practice: true, reason_code: "goods_returned" }], "8", "944.00") });
    go("/b/b-1/documents/doc-1");
    expect(await screen.findByRole("link", { name: "Adjust invoice" })).toHaveAttribute("href", "/b/b-1/documents/doc-1/adjust");
    const notes = await screen.findByRole("region", { name: "Credit and debit notes" });
    expect(notes).toHaveTextContent("PR-CN-0001");
    expect(notes).toHaveTextContent("−₹236.00");
    expect(notes).toHaveTextContent(/Still on the invoice\s*₹944.00/);
  });

  it("credits returned goods by quantity with one key, then opens the note", async () => {
    server.reply(`${B}/profile`, { status: 200, body: { stock_tracking: true, stock_since: "2026-11-01T09:00:00Z", version: 1 } });
    server.reply(`GET ${B}/documents/doc-1`, { status: 200, body: invoice });
    server.reply(`GET ${B}/documents/doc-1/credit`, { status: 200, body: credit() });
    server.reply(`POST ${B}/documents/doc-1/credit-notes`, { status: 422, body: { error: { code: "credit_quantity_too_high", message: "At most 10 can be credited on this line", field: "lines.0.quantity" } } }, { status: 201, body: note });
    server.reply(`GET ${B}/documents/cn-1`, { status: 200, body: note });
    go("/b/b-1/documents/doc-1/adjust");
    const create = await screen.findByRole("button", { name: "Create practice credit note" });
    expect(create).toBeDisabled();
    expect(screen.getByText(/reverses the matching input tax credit/)).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "Quantity to credit, Aloe Vera Gel" }), { target: { value: "12" } });
    fireEvent.click(screen.getByRole("radio", { name: "Returned and written off" }));
    fireEvent.click(create);
    expect(await screen.findByText("At most 10 can be credited on this line")).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "Quantity to credit, Aloe Vera Gel" }), { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: "Create practice credit note" }));
    expect(await screen.findByRole("heading", { name: "Credit note issued PR-CN-0001" })).toBeInTheDocument();
    const posts = server.sent.filter((s) => s.method === "POST" && s.path === `${B}/documents/doc-1/credit-notes`);
    expect(posts).toHaveLength(2);
    expect(posts[1].body).toMatchObject({ reason: "goods_returned", stock_treatment: "write_off", lines: [{ original_line_id: "l-1", quantity: "2" }] });
    expect(posts[0].headers.get("Idempotency-Key")).toBe(posts[1].headers.get("Idempotency-Key"));
    expect(window.location.pathname).toBe("/b/b-1/documents/cn-1");
  });

  it("asks nothing about stock for returned goods while the business doesn't track stock (#800)", async () => {
    server.reply(`${B}/profile`, { status: 200, body: { stock_tracking: false, stock_since: null, version: 1 } });
    server.reply(`GET ${B}/documents/doc-1`, { status: 200, body: invoice });
    server.reply(`GET ${B}/documents/doc-1/credit`, { status: 200, body: credit() });
    server.reply(`POST ${B}/documents/doc-1/credit-notes`, { status: 201, body: note });
    server.reply(`GET ${B}/documents/cn-1`, { status: 200, body: note });
    go("/b/b-1/documents/doc-1/adjust");
    const create = await screen.findByRole("button", { name: "Create practice credit note" });
    await vi.waitFor(() => expect(server.paths()).toContain(`${B}/profile`));
    expect(screen.queryByRole("radio", { name: "Back to stock" })).not.toBeInTheDocument();
    expect(screen.queryByText(/go back to stock/)).not.toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "Quantity to credit, Aloe Vera Gel" }), { target: { value: "2" } });
    fireEvent.click(create);
    expect(await screen.findByRole("heading", { name: "Credit note issued PR-CN-0001" })).toBeInTheDocument();
    const post = server.sent.find((s) => s.method === "POST" && s.path === `${B}/documents/doc-1/credit-notes`)!;
    expect(post.body).toMatchObject({ reason: "goods_returned", stock_treatment: null });
  });

  it("credits a price that was too high by taxable value, with no stock choice", async () => {
    server.reply(`GET ${B}/documents/doc-1`, { status: 200, body: invoice });
    server.reply(`GET ${B}/documents/doc-1/credit`, { status: 200, body: credit() });
    server.reply(`POST ${B}/documents/doc-1/credit-notes`, { status: 201, body: { ...note, reason_code: "value_too_high" } });
    server.reply(`GET ${B}/documents/cn-1`, { status: 200, body: note });
    go("/b/b-1/documents/doc-1/adjust");
    fireEvent.change(await screen.findByRole("combobox", { name: "Reason" }), { target: { value: "value_too_high" } });
    expect(screen.queryByRole("radio", { name: "Back to stock" })).not.toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "Taxable value to credit, Aloe Vera Gel" }), { target: { value: "150.50" } });
    fireEvent.click(screen.getByRole("button", { name: "Create practice credit note" }));
    await screen.findByRole("heading", { name: "Credit note issued PR-CN-0001" });
    const post = server.sent.find((s) => s.method === "POST" && s.path === `${B}/documents/doc-1/credit-notes`);
    expect(post?.body).toMatchObject({ reason: "value_too_high", stock_treatment: null, lines: [{ original_line_id: "l-1", taxable: "150.50" }] });
  });

  it("credits a discount given after the sale by taxable value, with the buyer-ITC line (#720)", async () => {
    const reasons = { ...credit().reasons, discount: "Discount given after the sale" };
    server.reply(`GET ${B}/documents/doc-1`, { status: 200, body: invoice });
    server.reply(`GET ${B}/documents/doc-1/credit`, { status: 200, body: { ...credit(), reasons } });
    server.reply(`POST ${B}/documents/doc-1/credit-notes`, { status: 201, body: { ...note, reason_code: "discount" } });
    server.reply(`GET ${B}/documents/cn-1`, { status: 200, body: note });
    go("/b/b-1/documents/doc-1/adjust");
    fireEvent.change(await screen.findByRole("combobox", { name: "Reason" }), { target: { value: "discount" } });
    expect(screen.queryByRole("radio", { name: "Back to stock" })).not.toBeInTheDocument();
    expect(screen.getByText(/the tax comes off your return only after the buyer reverses/)).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "Taxable value to credit, Aloe Vera Gel" }), { target: { value: "100.00" } });
    fireEvent.click(screen.getByRole("button", { name: "Create practice credit note" }));
    await screen.findByRole("heading", { name: "Credit note issued PR-CN-0001" });
    const post = server.sent.find((s) => s.method === "POST" && s.path === `${B}/documents/doc-1/credit-notes`);
    expect(post?.body).toMatchObject({ reason: "discount", stock_treatment: null, lines: [{ original_line_id: "l-1", taxable: "100.00" }] });
  });

  it("tells a seller to a buyer without a GSTIN to reduce only tax given back (s.34(2) proviso, #720)", async () => {
    server.reply(`GET ${B}/documents/doc-1`, { status: 200, body: invoice });
    server.reply(`GET ${B}/documents/doc-1/credit`, { status: 200, body: { ...credit(), buyer_registered: false } });
    go("/b/b-1/documents/doc-1/adjust");
    expect(await screen.findByText(/Only reduce tax you actually gave back to the buyer/)).toBeInTheDocument();
    expect(screen.queryByText(/reverses the matching input tax credit/)).not.toBeInTheDocument();
    expect(screen.queryByRole("option", { name: "Discount given after the sale" })).not.toBeInTheDocument();
  });

  it("says when an invoice has been credited in full", async () => {
    server.reply(`GET ${B}/documents/doc-1`, { status: 200, body: invoice });
    server.reply(`GET ${B}/documents/doc-1/credit`, { status: 200, body: credit([], "0", "0.00") });
    go("/b/b-1/documents/doc-1/adjust");
    expect(await screen.findByText(/credited in full/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Create practice credit note" })).not.toBeInTheDocument();
  });

  it("shows a note with its invoice, reason and stock, practice-marked, and no Adjust button", async () => {
    server.reply(`GET ${B}/documents/cn-1`, { status: 200, body: note });
    go("/b/b-1/documents/cn-1");
    expect(await screen.findByRole("heading", { name: "Credit note issued PR-CN-0001" })).toBeInTheDocument();
    const parties = screen.getByRole("region", { name: "Parties" });
    expect(screen.getByRole("link", { name: "PR-0042" })).toHaveAttribute("href", "/b/b-1/documents/doc-1");
    expect(parties).toHaveTextContent("Goods returned");
    expect(parties).toHaveTextContent("Back to stock");
    expect(screen.getByText(/Practice credit note\./)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Adjust invoice" })).not.toBeInTheDocument();
    expect(screen.getByText("Credited").nextElementSibling).toHaveTextContent("₹236.00");
    expect(server.paths()).not.toContain(`${B}/documents/cn-1/credit`);
  });
});

describe("debit notes", () => {
  const debitNote = {
    ...note, id: "dn-1", kind: "debit_note", doc_number: "PR-DN-0001", doc_total: "177.00", taxable_total: "150.00", cgst_total: "13.50", sgst_total: "13.50",
    lines: [line("—", "150.00", "13.50", "177.00")], reason: "Taxable value charged too low", reason_code: "value_too_low", stock_treatment: null,
  }; // fmt: skip

  it("adds a value charged too low with one key, then opens the debit note", async () => {
    server.reply(`GET ${B}/documents/doc-1`, { status: 200, body: invoice });
    server.reply(`GET ${B}/documents/doc-1/credit`, { status: 200, body: credit() });
    server.reply(`POST ${B}/documents/doc-1/debit-notes`, { status: 201, body: debitNote });
    server.reply(`GET ${B}/documents/dn-1`, { status: 200, body: debitNote });
    go("/b/b-1/documents/doc-1/adjust");
    fireEvent.click(await screen.findByRole("radio", { name: /Debit note/ }));
    expect(screen.getByText(/Required when an invoice charged too little/)).toBeInTheDocument();
    const create = screen.getByRole("button", { name: "Create practice debit note" });
    expect(create).toBeDisabled();
    fireEvent.change(screen.getByRole("textbox", { name: "Extra taxable value, Aloe Vera Gel" }), { target: { value: "150.00" } });
    fireEvent.click(screen.getByRole("button", { name: "Create practice debit note" }));
    expect(await screen.findByRole("heading", { name: "Debit note issued PR-DN-0001" })).toBeInTheDocument();
    expect(screen.getByText(/Practice debit note\./)).toBeInTheDocument();
    expect(screen.getByText("Added").nextElementSibling).toHaveTextContent("₹177.00");
    const post = server.sent.find((s) => s.method === "POST" && s.path === `${B}/documents/doc-1/debit-notes`);
    expect(post?.body).toMatchObject({ reason: "value_too_low", lines: [{ original_line_id: "l-1", taxable: "150.00" }] });
    expect(post?.headers.get("Idempotency-Key")).toBeTruthy();
  });

  it("adds more goods sent by quantity, opened straight from #debit", async () => {
    server.reply(`GET ${B}/documents/doc-1`, { status: 200, body: invoice });
    server.reply(`GET ${B}/documents/doc-1/credit`, { status: 200, body: credit() });
    server.reply(`POST ${B}/documents/doc-1/debit-notes`, { status: 201, body: { ...debitNote, reason_code: "more_goods" } });
    server.reply(`GET ${B}/documents/dn-1`, { status: 200, body: debitNote });
    go("/b/b-1/documents/doc-1/adjust#debit");
    fireEvent.change(await screen.findByRole("combobox", { name: "Reason" }), { target: { value: "more_goods" } });
    expect(screen.getByText(/leaves stock/)).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "Extra quantity, Aloe Vera Gel" }), { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: "Create practice debit note" }));
    await screen.findByRole("heading", { name: "Debit note issued PR-DN-0001" });
    const post = server.sent.find((s) => s.method === "POST" && s.path === `${B}/documents/doc-1/debit-notes`);
    expect(post?.body).toMatchObject({ reason: "more_goods", lines: [{ original_line_id: "l-1", quantity: "2" }] });
  });

  it("lists a debit note on its invoice as adding, and in the issued list", async () => {
    server.reply(`GET ${B}/documents/doc-1`, { status: 200, body: invoice });
    server.reply(`GET ${B}/documents/doc-1/credit`, { status: 200, body: credit([{ id: "dn-1", kind: "debit_note", doc_number: "PR-DN-0001", doc_date: "2026-11-21", doc_total: "177.00", is_practice: true, reason_code: "value_too_low" }], "10", "1357.00") });
    go("/b/b-1/documents/doc-1");
    const notes = await screen.findByRole("region", { name: "Credit and debit notes" });
    expect(notes).toHaveTextContent("Debit note");
    expect(notes).toHaveTextContent("+₹177.00");
  });

  it("refuses cancel up front when a debit note exists", async () => {
    server.reply(`GET ${B}/documents/doc-1`, { status: 200, body: invoice });
    server.reply(`GET ${B}/documents/doc-1/credit`, { status: 200, body: credit([{ id: "dn-1", kind: "debit_note", doc_number: "PR-DN-0001", doc_date: "2026-11-21", doc_total: "177.00", is_practice: true, reason_code: "value_too_low" }]) });
    go("/b/b-1/documents/doc-1/adjust#cancel");
    expect((await screen.findByText(/can't be cancelled/)).parentElement).toHaveTextContent("Debit note PR-DN-0001 already exists");
  });
});

describe("cancelling an invoice", () => {
  it("needs the declaration, sends one key, and then shows the invoice as cancelled", async () => {
    server.reply(`GET ${B}/documents/doc-1`, { status: 200, body: invoice }, { status: 200, body: { ...invoice, cancel_reason: "raised_in_error" } });
    server.reply(`GET ${B}/documents/doc-1/credit`, { status: 200, body: credit() });
    server.reply(
      `POST ${B}/documents/doc-1/cancel`,
      { status: 409, body: { error: { code: "return_filed", message: "The return that holds this invoice is already filed, so it can't be cancelled", fix: "Make a credit note instead" } } },
      { status: 200, body: { ...invoice, cancel_reason: "raised_in_error" } },
    );
    go("/b/b-1/documents/doc-1/adjust#cancel");
    const button = await screen.findByRole("button", { name: "Cancel invoice PR-0042" });
    expect(button).toBeDisabled();
    expect(screen.getByText(/e-way bill portal within 24 hours of making it, and before it\s+is checked in transit/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: "Duplicate of another invoice" }));
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument(); // a duplicate needs no declaration
    expect(screen.getByRole("button", { name: "Cancel invoice PR-0042" })).toBeDisabled(); // but it names the kept invoice
    fireEvent.change(screen.getByRole("textbox", { name: "The invoice you are keeping" }), { target: { value: "PR-0041" } });
    expect(screen.getByRole("button", { name: "Cancel invoice PR-0042" })).toBeEnabled();
    fireEvent.click(screen.getByRole("radio", { name: "Raised by mistake" }));
    fireEvent.click(screen.getByRole("checkbox", { name: /were not dispatched or delivered to the buyer/ }));
    fireEvent.click(button);
    expect(await screen.findByText("Make a credit note instead")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel invoice PR-0042" }));
    expect(await screen.findByRole("heading", { name: "Invoice cancelled PR-0042" })).toBeInTheDocument();
    expect(screen.getByText(/raised by mistake/)).toBeInTheDocument();
    const posts = server.sent.filter((s) => s.method === "POST" && s.path === `${B}/documents/doc-1/cancel`);
    expect(posts).toHaveLength(2);
    expect(posts[1].body).toEqual({ reason: "raised_in_error", declared_not_delivered: true, duplicate_of: null });
    expect(posts[0].headers.get("Idempotency-Key")).toBe(posts[1].headers.get("Idempotency-Key"));
  });

  it("refuses up front when a credit note exists", async () => {
    server.reply(`GET ${B}/documents/doc-1`, { status: 200, body: invoice });
    server.reply(`GET ${B}/documents/doc-1/credit`, { status: 200, body: credit([{ id: "cn-1", doc_number: "PR-CN-0001", doc_date: "2026-11-20", doc_total: "236.00", is_practice: true, reason_code: "goods_returned" }], "8", "944.00") });
    go("/b/b-1/documents/doc-1/adjust");
    fireEvent.click(await screen.findByRole("radio", { name: /Cancel the invoice/ }));
    expect(screen.getByText(/can't be cancelled/).parentElement).toHaveTextContent("Credit note PR-CN-0001 already exists");
    expect(screen.queryByRole("button", { name: /Cancel invoice/ })).not.toBeInTheDocument();
  });

  it("marks a cancelled invoice in the issued list", async () => {
    server.reply(`GET ${B}/documents`, { status: 200, body: { documents: [{ ...invoice, cancel_reason: "duplicate" }], has_more: false } });
    go("/b/b-1/documents");
    expect(await screen.findByText("Cancelled")).toBeInTheDocument();
  });
});
