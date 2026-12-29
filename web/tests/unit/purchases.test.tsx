import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { confirmBody, isoDate, linesDiffer, startingState } from "../../src/screens/purchases/ReviewPage";
import { fakeApi } from "./fakeApi";

vi.mock("../../src/features", () => ({ FEATURES: { invoicing: true } })); // R2 screens

const REFRESH = "/api/v1/auth/refresh";
const ME = "/api/v1/me/businesses";
const B = "/api/v1/b/b-1";
const me = (role = "owner") => ({ status: 200, body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: "19ABCDE1234F1Z5", role }] } });
const draft = (over: Record<string, unknown> = {}) => ({
  id: "d-1", file_id: "f-1", file_name: "bill.pdf", ordinal: 1, reader: "pdf_text_v1", pages: [1], doc_type: "Invoice",
  supplier_gstin: "19ABCDE1234F1ZX", doc_number: "SUP-1", doc_date: "03-07-2026", invoice_total: "236.00", unclear: [], decision: null, purpose: "resale" as const,
  lines: [{ id: "l-1", line_no: 1, page: 1, hsn: "6109", quantity: "2", unit: "PCS", taxable_value: "200.00", gst_rate: "18", igst: null, cgst: "18.00", sgst: "18.00", cess: null, unclear: [] }],
  ...over,
});

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
  server.reply(ME, me(), me());
});
afterEach(() => vi.unstubAllGlobals());

const open = (path: string) => {
  window.history.replaceState(null, "", path);
  render(<App />);
};

describe("purchase invoices", () => {
  const noFiles = { status: 200, body: { files: [], has_more: false } };
  const noDrafts = { status: 200, body: { drafts: [], has_more: false } };
  const noInvoices = { status: 200, body: { invoices: [], has_more: false } };
  const query = (path: string) => server.sent.filter((s) => s.path === path).map((s) => new URL(s.url).searchParams.get("purpose"));

  it("takes uploads without asking for a business type", async () => {
    server.reply(`${B}/purchase-files`, noFiles);
    server.reply(`${B}/purchase-drafts`, noDrafts, noDrafts);
    server.reply(`${B}/purchase-invoices`, noInvoices);
    open("/b/b-1/purchases");
    expect(await screen.findByLabelText(/Choose a bill for goods you'll sell/)).toBeInTheDocument();
    expect(screen.queryByText(/what kind of business/)).toBeNull();
    expect(server.paths()).not.toContain(`${B}/profile`);
  });

  it("lists what waits for a check and the files, once a type is chosen", async () => {
    server.reply(`${B}/purchase-files`, { status: 200, body: { files: [{ id: "f-9", file_name: "photo.jpg", size_bytes: 9, kind: "image", status: "rejected", reject_reason: "not_an_image", reject_message: "This file isn't a photo we can keep.", created_at: "2026-11-18T10:00:00Z", purpose: "resale" }], has_more: false } });
    const partly = draft({ id: "d-3", doc_number: "SUP-3", unclear: ["doc_date"] });
    const two = { status: 200, body: { drafts: [draft(), draft({ id: "d-2", reader: "none", doc_number: null }), partly], has_more: false } };
    server.reply(`${B}/purchase-drafts`, two, noDrafts);
    server.reply(`${B}/purchase-invoices`, {
      status: 200,
      body: { invoices: [{ review_id: "r-1", draft_id: "d-0", supplier_gstin: "19ABCDE1234F1ZX", supplier_name: "Herbal Basics", doc_number: "HB/2210", doc_date: "2026-11-24", invoice_total: null, line_count: 5, created_at: "2026-11-24T10:00:00Z", purpose: "resale", reverse_charge: false, tax_total: "4482.00" }], has_more: false },
    });
    open("/b/b-1/purchases");
    expect(await screen.findByRole("link", { name: "Invoice SUP-1" })).toHaveAttribute("href", "/b/b-1/purchases/d-1");
    expect(screen.getByRole("link", { name: /Invoice to type in/ })).toBeInTheDocument();
    expect(within(screen.getByRole("link", { name: "Invoice SUP-1" }).closest("tr")!).getByText("Read")).toBeInTheDocument();
    // #851: a reading with fields to check is not shown as simply "Read".
    expect(within(screen.getByRole("link", { name: "Invoice SUP-3" }).closest("tr")!).getByText("Partly read: check it")).toBeInTheDocument();
    const file = screen.getByText("photo.jpg").closest("tr")!;
    expect(within(file).getByText("This file isn't a photo we can keep.")).toBeInTheDocument();
    const bill = (await screen.findByText("HB/2210")).closest("tr")!;
    expect(within(bill).getByText("₹4,482.00")).toBeInTheDocument();
    expect(within(screen.getByRole("tab", { name: /Goods I'll sell/ })).getByText("3")).toBeInTheDocument();
    expect(query(`${B}/purchase-files`)).toEqual(["resale"]);
  });

  it("has a second section for setup and business use, which uploads under that section (#546)", async () => {
    server.reply(`${B}/purchase-files`, noFiles, noFiles, noFiles);
    server.reply(`${B}/purchase-drafts`, noDrafts, noDrafts, noDrafts);
    server.reply(`${B}/purchase-invoices`, noInvoices, noInvoices);
    open("/b/b-1/purchases?section=business_use");
    expect(await screen.findByRole("tab", { name: /Setup and business use/ })).toHaveAttribute("aria-selected", "true");
    const input = await screen.findByLabelText(/Choose a bill for your business's own use/);
    expect(screen.getByText(/Nothing is added to your products or stock/)).toBeInTheDocument();
    server.reply(`POST ${B}/purchase-files`, { status: 500 });
    fireEvent.change(input, { target: { files: [new File(["%PDF-"], "laptop.pdf", { type: "application/pdf" })] } });
    await screen.findByRole("alert").catch(() => undefined);
    const started = server.sent.find((s) => s.method === "POST" && s.path === `${B}/purchase-files`);
    expect(started?.body).toMatchObject({ file_name: "laptop.pdf", purpose: "business_use" });
    expect(query(`${B}/purchase-invoices`)).toContain("business_use");
    fireEvent.click(screen.getByRole("tab", { name: /Goods I'll sell/ }));
    expect(await screen.findByLabelText(/Choose a bill for goods you'll sell/)).toBeInTheDocument();
  });

  it("moves ticked bills to the other section, and says which one stopped it when one is confirmed (#954)", async () => {
    const two = { status: 200, body: { drafts: [draft({ purpose: "business_use" }), draft({ id: "d-2", file_id: "f-2", file_name: "b2.pdf", doc_number: "SUP-2", purpose: "business_use" })], has_more: false } };
    server.reply(`GET ${B}/purchase-files`, noFiles, noFiles, noFiles, noFiles);
    server.reply(`GET ${B}/purchase-drafts`, two, two, two, two);
    server.reply(`GET ${B}/purchase-invoices`, noInvoices, noInvoices, noInvoices, noInvoices);
    server.reply(`POST ${B}/purchase-files/move`, { status: 409, body: { error: { code: "purchase_file_confirmed", message: "Nothing was moved: already confirmed, so it stays in its section: b2.pdf.", fix: "Nothing was moved: already confirmed, so it stays in its section: b2.pdf." } } }, { status: 200, body: { files: [], has_more: false } });
    open("/b/b-1/purchases?section=business_use");
    const button = await screen.findByRole("button", { name: "Tick bills to move them to Goods I'll sell" });
    expect(button).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox", { name: "Tick invoice SUP-1" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Tick invoice SUP-2" }));
    fireEvent.click(screen.getByRole("button", { name: "Move 2 bills to Goods I'll sell" }));
    expect(await screen.findByText(/Nothing was moved: already confirmed/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "Tick invoice SUP-2" }));
    fireEvent.click(screen.getByRole("button", { name: "Move 1 bill to Goods I'll sell" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Moved. They are now under Goods I'll sell");
    fireEvent.click(screen.getByRole("tab", { name: /Goods I'll sell/ }));
    expect(await screen.findByRole("button", { name: "Tick bills to move them to Setup and business use" })).toBeDisabled(); // each tab offers the other section
    const sent = server.sent.filter((x) => x.path === `${B}/purchase-files/move`).map((x) => x.body);
    expect(sent).toEqual([{ file_ids: ["f-1", "f-2"], purpose: "resale" }, { file_ids: ["f-1"], purpose: "resale" }]);
  });

  it("suggests moving marketplace fee bills to their own section in one press, and opens that tab (#962)", async () => {
    const fees = { status: 200, body: { drafts: [draft({ purpose: "business_use", suggested_purpose: "marketplace_fees" }), draft({ id: "d-2", file_id: "f-2", doc_number: "SUP-2", purpose: "business_use" })], has_more: false } };
    server.reply(`GET ${B}/purchase-files`, noFiles, noFiles, noFiles, noFiles, noFiles, noFiles);
    server.reply(`GET ${B}/purchase-drafts`, fees, fees, fees, fees, fees, fees);
    server.reply(`GET ${B}/purchase-invoices`, noInvoices, noInvoices, noInvoices, noInvoices, noInvoices, noInvoices);
    server.reply(`POST ${B}/purchase-files/move`, { status: 200, body: { files: [], has_more: false } });
    open("/b/b-1/purchases?section=business_use");
    expect(await screen.findByText(/1 bill looks like a marketplace's fee invoice/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Move it to Marketplace fees" }));
    await vi.waitFor(() => expect(server.sent.filter((x) => x.path === `${B}/purchase-files/move`).map((x) => x.body)).toEqual([{ file_ids: ["f-1"], purpose: "marketplace_fees" }]));
    fireEvent.click(screen.getByRole("tab", { name: /Marketplace fees/ }));
    expect(await screen.findByLabelText(/Choose a marketplace's fee invoice/)).toBeInTheDocument();
    expect(query(`${B}/purchase-invoices`)).toContain("marketplace_fees");
  });

  it("offers no ticking to a member who can't upload (#954)", async () => {
    resetSessionForTests();
    server = fakeApi();
    server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
    server.reply(ME, me("ca"), me("ca"));
    server.reply(`GET ${B}/purchase-files`, noFiles, noFiles);
    server.reply(`GET ${B}/purchase-drafts`, { status: 200, body: { drafts: [draft()], has_more: false } }, noDrafts);
    server.reply(`GET ${B}/purchase-invoices`, noInvoices, noInvoices);
    open("/b/b-1/purchases");
    expect(await screen.findByText("Invoice SUP-1")).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).toBeNull();
  });

  it("sends several bills one after the other, names the one that failed, and marks a bill already confirmed (#951)", async () => {
    server.reply(`GET ${B}/purchase-files`, noFiles, noFiles);
    server.reply(`GET ${B}/purchase-drafts`, { status: 200, body: { drafts: [draft({ already_confirmed: true })], has_more: false } }, noDrafts);
    server.reply(`GET ${B}/purchase-invoices`, noInvoices, noInvoices);
    open("/b/b-1/purchases");
    expect(await screen.findByText("Duplicate: already confirmed")).toBeInTheDocument();
    server.reply(`POST ${B}/purchase-files`, { status: 422, body: { error: { code: "file_type_not_allowed", message: "Upload a PDF, or a JPG, PNG or HEIC photo" } } }, { status: 201, body: { file_id: "f-2", upload: { url: "https://store.test/up", fields: {}, expires_at: "2026-11-18T10:00:00Z" } } });
    server.reply("https://store.test/up", { status: 204 });
    server.reply("/up", { status: 204 });
    server.reply(`${B}/purchase-files/f-2/complete`, { status: 202, body: { job_id: "j-1" } });
    const file = (n: string) => new File(["%PDF-"], n);
    fireEvent.change(screen.getByLabelText(/Choose a bill for goods/), { target: { files: [file("a.txt"), file("b.pdf"), new File([], "empty.pdf")] } });
    expect(await screen.findByText(/a\.txt: That didn't work/)).toBeInTheDocument();
    expect(screen.getByText(/empty\.pdf: /)).toBeInTheDocument();
    expect(server.paths()).toContain(`${B}/purchase-files/f-2/complete`);
  });

  it("says when the lines with their tax don't come to the invoice total (#965)", async () => {
    server.reply(`${B}/purchase-drafts/d-1`, { status: 200, body: draft({ invoice_total: "240.00" }) });
    server.reply(`${B}/products`, { status: 200, body: { items: [], has_more: false } });
    open("/b/b-1/purchases/d-1");
    const total = await screen.findByLabelText("Invoice total (optional)");
    expect(total).toHaveAccessibleDescription("The lines come to ₹236.00 with tax. Check them.");
    fireEvent.change(total, { target: { value: "236" } });
    expect(total).not.toHaveAccessibleDescription(/lines come to/);
  });

  it("adds lines and their tax as whole paise, and stays quiet while anything is missing (#965)", () => {
    const l = (taxable: string, igst = "", cgst = "", sgst = "", cess = "") => ({ taxable, igst, cgst, sgst, cess });
    expect(linesDiffer("116.57", [l("5.16", "0.93"), l("7.63", "1.37"), l("86.00", "15.48")])).toBeNull();
    expect(linesDiffer("116.58", [l("5.16", "0.93"), l("7.63", "1.37"), l("86.00", "15.48")])).toBe("116.57");
    expect(linesDiffer("", [l("5.16", "0.93")])).toBeNull();
    expect(linesDiffer("10.00", [l("", "0.93")])).toBeNull();
    expect(linesDiffer("ten", [l("5.16")])).toBeNull();
    expect(linesDiffer("10.00", [])).toBeNull();
  });

  it("a line named like one of your products goes into it, and you can change that (#546)", async () => {
    const matched = { ...draft().lines[0], description: "Cotton tee", match: { product_id: "p-7", code: "TEE-1", name: "Cotton tee" } };
    server.reply(`${B}/purchase-drafts/d-1`, { status: 200, body: draft({ lines: [matched] }) });
    server.reply(`${B}/products`, { status: 200, body: { items: [], has_more: false } });
    open("/b/b-1/purchases/d-1");
    const pick = await screen.findByLabelText("Add line 1 to");
    expect(pick).toHaveValue("p-7");
    expect(pick).toHaveAccessibleDescription("Same name as your product TEE-1. Confirming adds the quantity to it.");
    expect(screen.queryByLabelText("Product code, line 1")).toBeNull();
    fireEvent.change(pick, { target: { value: "" } });
    expect(screen.getByLabelText("Product code, line 1")).toBeInTheDocument();
  });

  it("a setup bill sends no product, may leave HSN and quantity blank, and says nothing reaches stock (#546)", async () => {
    server.reply(`${B}/purchase-drafts/d-1`, { status: 200, body: draft({ purpose: "business_use" }) });
    server.reply(`${B}/products`, { status: 200, body: { items: [], has_more: false } });
    open("/b/b-1/purchases/d-1");
    expect(await screen.findByLabelText("What it is, line 1")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "This bill is for" })).toHaveValue("business_use");
    expect(screen.queryByLabelText("Add line 1 to")).toBeNull();
    fireEvent.change(screen.getByLabelText("What it is, line 1"), { target: { value: "Laptop" } });
    fireEvent.change(screen.getByLabelText("HSN or SAC (optional), line 1"), { target: { value: "" } });
    fireEvent.change(screen.getByLabelText("Quantity (optional), line 1"), { target: { value: "" } });
    fireEvent.click(screen.getByLabelText(/Reverse charge/));
    server.reply(`POST ${B}/purchase-drafts/d-1/confirm`, {
      status: 201,
      body: { review_id: "r-1", draft_id: "d-1", supplier_gstin: "19ABCDE1234F1ZX", supplier_name: null, doc_number: "SUP-1", doc_date: "2026-07-03", invoice_total: "236.00", line_count: 1, created_at: "2026-11-18T10:00:00Z", received: [], warnings: [], purpose: "business_use", reverse_charge: true, tax_total: "36.00" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm this bill" }));
    expect(await screen.findByText(/Nothing was added to your products or stock/)).toBeInTheDocument();
    const sent = server.sent.find((s) => s.method === "POST" && s.path.endsWith("/confirm"))!.body as Record<string, unknown>;
    expect(sent).toMatchObject({ purpose: "business_use", reverse_charge: true });
    expect((sent.lines as Record<string, unknown>[])[0]).toMatchObject({ product_id: null, new_item: null, product_name: "Laptop", hsn: null, quantity: null });
  });

  it("a bill confirmed with no date is told to enter the date, not that it didn't work (#807)", async () => {
    server.reply(`${B}/purchase-drafts/d-1`, { status: 200, body: draft({ doc_date: "" }) });
    server.reply(`${B}/products`, { status: 200, body: { items: [], has_more: false } });
    server.reply(`POST ${B}/purchase-drafts/d-1/confirm`, { status: 422, body: { error: { code: "invalid", message: "Input should be a valid date or datetime, input is too short", field: "doc_date" } } });
    open("/b/b-1/purchases/d-1");
    fireEvent.click(await screen.findByRole("button", { name: "Confirm and add to my products" }));
    expect(await screen.findByText("Enter the invoice date, then confirm.")).toBeInTheDocument();
    expect(screen.getByLabelText("Invoice date")).toHaveAccessibleDescription(/Enter the invoice date\./);
    expect(screen.queryByText(/didn't work/)).toBeNull();
  });

  it("a bill with no date takes the invoice date as each line's GST rate date once it is typed (#894)", async () => {
    server.reply(`${B}/purchase-drafts/d-1`, { status: 200, body: draft({ doc_date: "" }) });
    server.reply(`${B}/products`, { status: 200, body: { items: [], has_more: false } });
    open("/b/b-1/purchases/d-1");
    const from = (await screen.findByLabelText("GST rate applies from, line 1")) as HTMLInputElement;
    expect(from).toHaveValue("");
    fireEvent.change(screen.getByLabelText("Invoice date"), { target: { value: "2026-10-13" } });
    expect(screen.getByLabelText("GST rate applies from, line 1")).toHaveValue("2026-10-13");
    fireEvent.change(screen.getByLabelText("GST rate applies from, line 1"), { target: { value: "2026-09-22" } });
    fireEvent.change(screen.getByLabelText("Invoice date"), { target: { value: "2026-10-14" } });
    expect(screen.getByLabelText("GST rate applies from, line 1")).toHaveValue("2026-09-22"); // a date the person typed stays
  });

  it("a bill uploaded under goods can be moved to setup and business use before it is confirmed", async () => {
    server.reply(`${B}/purchase-drafts/d-1`, { status: 200, body: draft({ purpose: "resale" }) });
    server.reply(`${B}/products`, { status: 200, body: { items: [], has_more: false } });
    open("/b/b-1/purchases/d-1");
    expect(await screen.findByLabelText("Product name, line 1")).toBeInTheDocument();
    fireEvent.change(screen.getByRole("combobox", { name: "This bill is for" }), { target: { value: "business_use" } });
    expect(screen.getByLabelText("What it is, line 1")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Confirm this bill" })).toBeInTheDocument();
    const start = startingState(draft() as unknown as Parameters<typeof startingState>[0]);
    expect(confirmBody(start.head, start.lines, "business_use").lines[0]).toMatchObject({ product_id: null, new_item: null });
    expect(confirmBody(start.head, start.lines).received_on).toBeNull(); // blank: the goods came on the bill date (#550)
    expect(confirmBody({ ...start.head, received: "2026-11-05" }, start.lines).received_on).toBe("2026-11-05");
    fireEvent.change(screen.getByLabelText("Received on (optional)"), { target: { value: "2026-11-05" } });
  });

  it("marks each hard-to-read field and reads the note out with it, without a list above the form (#412)", async () => {
    const line = { id: "l-1", line_no: 1, page: 1, hsn: "6109", quantity: "2", unit: "PCS", taxable_value: "200.00", gst_rate: "18", igst: null, cgst: "18.00", sgst: "18.00", cess: null };
    server.reply(`${B}/purchase-drafts/d-1`, {
      status: 200,
      body: draft({ unclear: ["supplier_gstin", "doc_date"], lines: [{ ...line, unclear: ["hsn", "quantity", "taxable_value", "cgst", "sgst", "gst_rate"] }] }),
    });
    server.reply(`${B}/products`, { status: 200, body: { items: [], has_more: false } });
    open("/b/b-1/purchases/d-1");
    const note = "Hard to read. Please check.";
    expect(await screen.findByLabelText("Supplier GSTIN")).toHaveAccessibleDescription(note);
    expect(screen.getByLabelText("Invoice date")).toHaveAccessibleDescription(note);
    expect(screen.getByLabelText("Invoice number")).not.toHaveAccessibleDescription(note);
    for (const f of ["HSN", "Quantity", "Taxable value", "CGST", "SGST", "GST rate %"]) expect(screen.getByLabelText(`${f}, line 1`)).toHaveAccessibleDescription(note);
    expect(screen.getByLabelText("IGST, line 1")).not.toHaveAccessibleDescription(note);
    expect(screen.getByLabelText("HSN, line 1")).toHaveClass("unclear");
    expect(screen.getByLabelText("IGST, line 1")).not.toHaveClass("unclear");
    expect(document.querySelectorAll("input.unclear")).toHaveLength(8);
    expect(screen.getByText(/Fields in amber were hard to read/)).toBeInTheDocument();
    expect(screen.queryByText(/^Please check:/)).toBeNull();
  });

  it("shows what was read, and confirms exactly what is on the screen", async () => {
    server.reply(`${B}/profile`, { status: 200, body: { stock_tracking: true, stock_since: "2026-11-01T09:00:00Z", version: 1 } });
    server.reply(`${B}/purchase-drafts/d-1`, { status: 200, body: draft() });
    server.reply(`${B}/products`, { status: 200, body: { items: [], has_more: false } });
    open("/b/b-1/purchases/d-1");
    expect(await screen.findByLabelText("Supplier GSTIN")).toHaveValue("19ABCDE1234F1ZX");
    expect(screen.getByLabelText("Invoice date")).toHaveValue("2026-07-03");
    expect(screen.getByLabelText("Quantity, line 1")).toHaveValue("2");
    fireEvent.change(screen.getByLabelText("Product name, line 1"), { target: { value: "Cotton tee" } });
    fireEvent.change(screen.getByLabelText("Product code, line 1"), { target: { value: "TEE-1" } });
    server.reply(`${B}/purchase-code-check`, { status: 200, body: { code: "TEE-1", available: true } });
    fireEvent.blur(screen.getByLabelText("Product code, line 1"));
    expect(await screen.findByText("This code is free.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Unit code (UQC), line 1"), { target: { value: "pcs" } });
    server.reply(`POST ${B}/purchase-drafts/d-1/confirm`, {
      status: 201,
      body: { review_id: "r-1", draft_id: "d-1", supplier_gstin: "19ABCDE1234F1ZX", supplier_name: null, doc_number: "SUP-1", doc_date: "2026-07-03", invoice_total: "236.00", line_count: 1, created_at: "2026-11-18T10:00:00Z", received: [{ line_no: 1, product_id: "p-1", created_product: true, price_needed: true }], warnings: [{ line_no: 1, code: "unit_differs_from_product" }] },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm and add to my products" }));
    expect(await screen.findByText(/1 line added to your products and stock\. 1 still needs a selling price per 1 qty\./)).toBeInTheDocument();
    expect(server.sent.find((s) => s.path.endsWith("/confirm"))!.headers.get("Idempotency-Key")).toBeTruthy();
    expect(screen.getByText(/line 1: the unit differs from the one on your product/)).toBeInTheDocument();
    const sent = server.sent.find((s) => s.method === "POST" && s.path.endsWith("/confirm"))!.body as Record<string, unknown>;
    expect(sent).toMatchObject({ supplier_gstin: "19ABCDE1234F1ZX", doc_number: "SUP-1", doc_date: "2026-07-03", invoice_total: "236.00" });
    expect((sent.lines as Record<string, unknown>[])[0]).toMatchObject({
      draft_line_id: "l-1", product_id: null, product_name: "Cotton tee", hsn: "6109", quantity: "2", taxable_value: "200.00", gst_rate: "18", igst: "0", cgst: "18.00",
      new_item: { code: "TEE-1", uqc: "PCS", tax_category: "taxable", gst_rate: "18", rate_valid_from: "2026-07-03" },
    });
  });

  it("shows the server's refusal beside the field and keeps what was typed", async () => {
    server.reply(`${B}/purchase-drafts/d-1`, { status: 200, body: draft() });
    server.reply(`${B}/products`, { status: 200, body: { items: [], has_more: false } });
    open("/b/b-1/purchases/d-1");
    await screen.findByLabelText("Supplier GSTIN");
    server.reply(`POST ${B}/purchase-drafts/d-1/confirm`, { status: 422, body: { error: { code: "code_taken", message: "Another product already uses this code", field: "lines.0.code" } } });
    fireEvent.change(screen.getByLabelText("Product code, line 1"), { target: { value: "TEE-1" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm and add to my products" }));
    expect((await screen.findAllByText("Another product already uses this code")).length).toBeGreaterThan(0);
    expect(screen.getByLabelText("Product code, line 1")).toHaveValue("TEE-1");
  });

  it("a draft nothing could be read from starts with one empty line and says to type it in", async () => {
    server.reply(`${B}/purchase-drafts/d-1`, { status: 200, body: draft({ reader: "none", lines: [], supplier_gstin: null, doc_number: null, doc_date: null, invoice_total: null, unclear: ["supplier_gstin"] }) });
    server.reply(`${B}/products`, { status: 200, body: { items: [], has_more: false } });
    open("/b/b-1/purchases/d-1");
    expect(await screen.findByText(/We couldn't read this one, so please type it in/)).toBeInTheDocument();
    expect(screen.getByLabelText("Supplier GSTIN")).toHaveValue("");
    expect(screen.getByLabelText("Quantity, line 1")).toHaveValue("");
    expect(screen.queryByLabelText("Quantity, line 2")).toBeNull();
  });

  it("a bill AI could not read says why, with the reason for support (#851)", async () => {
    server.reply(`${B}/purchase-drafts/d-1`, { status: 200, body: draft({ reader: "none", lines: [], ai_outcome: "pdf_paid_reader_denied" }) });
    server.reply(`${B}/products`, { status: 200, body: { items: [], has_more: false } });
    open("/b/b-1/purchases/d-1");
    expect(await screen.findByText(/^AI reading isn't working right now, so AI didn't read this bill\. \(Reason: denied\.\) Please type it in from the paper\./)).toBeInTheDocument();
  });

  it("a PDF read only in part says why AI didn't finish it, above the form (#851)", async () => {
    server.reply(`${B}/purchase-drafts/d-1`, { status: 200, body: draft({ reader: "pdf_text_v1", ai_outcome: "pdf_paid_reader_denied" }) });
    server.reply(`${B}/products`, { status: 200, body: { items: [], has_more: false } });
    open("/b/b-1/purchases/d-1");
    expect(await screen.findByText("AI reading isn't working right now, so AI didn't read this bill. (Reason: denied.)")).toBeInTheDocument();
    expect(screen.getByText(/^Compare with the paper\./)).toBeInTheDocument();
  });

  it("a HEIC photo says to use JPG next time (#851)", async () => {
    server.reply(`${B}/purchase-drafts/d-1`, { status: 200, body: draft({ reader: "none", lines: [], ai_outcome: "file_kind_not_read" }) });
    server.reply(`${B}/products`, { status: 200, body: { items: [], has_more: false } });
    open("/b/b-1/purchases/d-1");
    expect(await screen.findByText(/AI can't read HEIC photos\. Next time, take or save the photo as JPG\./)).toBeInTheDocument();
  });

  it("a bill read in full says nothing about AI", async () => {
    server.reply(`${B}/purchase-drafts/d-1`, { status: 200, body: draft({ ai_outcome: null }) });
    server.reply(`${B}/products`, { status: 200, body: { items: [], has_more: false } });
    open("/b/b-1/purchases/d-1");
    await screen.findByLabelText("Supplier GSTIN");
    expect(screen.queryByText(/AI didn't read/)).toBeNull();
  });

  it("a bill read by AI says to check every field and fills in the supplier's name (#595)", async () => {
    server.reply(`${B}/purchase-drafts/d-1`, { status: 200, body: draft({ reader: "ai_bedrock_v1", supplier_name: "Made-up Supplies" }) });
    server.reply(`${B}/products`, { status: 200, body: { items: [], has_more: false } });
    open("/b/b-1/purchases/d-1");
    expect(await screen.findByText(/Read by AI from your photo or scan\. AI can misread/)).toBeInTheDocument();
    expect(screen.getByLabelText("Supplier name (optional)")).toHaveValue("Made-up Supplies");
    expect(screen.queryByText(/Practice reading/)).toBeNull();
  });

  it("the demo's practice reading says its values are made up (#595)", async () => {
    server.reply(`${B}/purchase-drafts/d-1`, { status: 200, body: draft({ reader: "ai_practice_v1" }) });
    server.reply(`${B}/products`, { status: 200, body: { items: [], has_more: false } });
    open("/b/b-1/purchases/d-1");
    expect(await screen.findByText(/Practice reading \(demo only\): these values are made up/)).toBeInTheDocument();
  });

  it("offers a camera button that sends the photo like any other bill (#595)", async () => {
    server.reply(`${B}/purchase-files`, noFiles, noFiles);
    server.reply(`${B}/purchase-drafts`, { status: 200, body: { drafts: [draft({ reader: "ai_bedrock_v1" })], has_more: false } }, noDrafts);
    server.reply(`${B}/purchase-invoices`, noInvoices);
    open("/b/b-1/purchases");
    const camera = (await screen.findByLabelText("Take a photo of the bill")) as HTMLInputElement;
    expect(camera.getAttribute("capture")).toBe("environment");
    expect(camera.accept).toBe("image/*");
    expect(await screen.findByText("Read by AI: check it")).toBeInTheDocument();
  });

  it("a decided draft cannot be edited", async () => {
    server.reply(`${B}/purchase-drafts/d-1`, { status: 200, body: draft({ decision: "confirmed" }) });
    server.reply(`${B}/products`, { status: 200, body: { items: [], has_more: false } });
    open("/b/b-1/purchases/d-1");
    expect(await screen.findByText(/This invoice was confirmed/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Confirm and add/ })).toBeNull();
  });
});

describe("an invoice that is already confirmed (#645)", () => {
  const DUP = `${B}/purchase-duplicate-check`;
  const openDraft = async () => {
    server.reply(`${B}/purchase-drafts/d-1`, { status: 200, body: draft() });
    server.reply(`${B}/products`, { status: 200, body: { items: [], has_more: false } });
    open("/b/b-1/purchases/d-1");
    await screen.findByLabelText("Supplier GSTIN");
  };

  it("says so as soon as the supplier, number and date are typed, before any line", async () => {
    await openDraft();
    server.reply(DUP, { status: 200, body: { duplicate: true } });
    fireEvent.blur(screen.getByLabelText("Invoice number"));
    expect(await screen.findByText(/You've already confirmed this invoice from this supplier\./)).toBeInTheDocument();
    const asked = server.sent.find((s) => s.path === DUP)!;
    expect(Object.fromEntries(new URL(asked.url).searchParams)).toEqual({ supplier_gstin: "19ABCDE1234F1ZX", doc_number: "SUP-1", doc_date: "2026-07-03" });
    expect(screen.getByLabelText("Invoice number")).toHaveAttribute("aria-invalid", "true");
    // changing the number clears it until the field is left again, and a new number is not a duplicate
    fireEvent.change(screen.getByLabelText("Invoice number"), { target: { value: "SUP-2" } });
    expect(screen.queryByText(/already confirmed this invoice/)).toBeNull();
    server.reply(DUP, { status: 200, body: { duplicate: false } });
    fireEvent.blur(screen.getByLabelText("Invoice number"));
    await vi.waitFor(() => expect(server.sent.filter((s) => s.path === DUP)).toHaveLength(2));
    expect(new URL(server.sent.filter((s) => s.path === DUP)[1].url).searchParams.get("doc_number")).toBe("SUP-2");
    expect(screen.queryByText(/already confirmed this invoice/)).toBeNull();
  });

  it("does not ask until all three are filled in", async () => {
    await openDraft();
    fireEvent.change(screen.getByLabelText("Invoice date"), { target: { value: "" } });
    fireEvent.blur(screen.getByLabelText("Invoice number"));
    fireEvent.blur(screen.getByLabelText("Supplier GSTIN"));
    await new Promise((ok) => setTimeout(ok, 0));
    expect(server.paths()).not.toContain(DUP);
  });
});

describe("leaving the review screen before the bill is confirmed (#644)", () => {
  const listReplies = () => {
    server.reply(`${B}/purchase-files`, { status: 200, body: { files: [], has_more: false } });
    server.reply(`${B}/purchase-drafts`, { status: 200, body: { drafts: [], has_more: false } }, { status: 200, body: { drafts: [], has_more: false } });
    server.reply(`${B}/purchase-invoices`, { status: 200, body: { invoices: [], has_more: false } });
  };
  const openDraft = async () => {
    server.reply(`${B}/purchase-drafts/d-1`, { status: 200, body: draft() });
    server.reply(`${B}/products`, { status: 200, body: { items: [], has_more: false } });
    open("/b/b-1/purchases/d-1");
    await screen.findByLabelText("Supplier GSTIN");
  };
  const unload = () => {
    const e = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(e);
    return e.defaultPrevented;
  };
  const goToList = () => fireEvent.click(screen.getAllByRole("link", { name: "Purchase invoices" })[0]); // the sidebar or the breadcrumb

  it("leaves at once when nothing was changed", async () => {
    await openDraft();
    expect(unload()).toBe(false);
    listReplies();
    goToList();
    expect(await screen.findByLabelText(/Choose a bill for goods you'll sell/)).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("asks before leaving with unsaved edits: Stay keeps what was typed, Leave anyway goes", async () => {
    await openDraft();
    fireEvent.change(screen.getByLabelText("Invoice number"), { target: { value: "SUP-2" } });
    expect(unload()).toBe(true); // a reload or a closed tab gets the browser's own question
    goToList();
    const ask = await screen.findByRole("dialog", { name: "Leave without confirming?" });
    expect(within(ask).getByText(/What you typed on this bill isn't saved/)).toBeInTheDocument();
    fireEvent.click(within(ask).getByRole("button", { name: "Stay on this page" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByLabelText("Invoice number")).toHaveValue("SUP-2");
    listReplies();
    goToList();
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Leave anyway" }));
    expect(await screen.findByLabelText(/Choose a bill for goods you'll sell/)).toBeInTheDocument();
  });

  it("asks while a confirm is being sent, and goes on by itself once it is saved", async () => {
    await openDraft();
    let release = () => {};
    const held = new Promise<void>((ok) => (release = ok));
    server.reply(`POST ${B}/purchase-drafts/d-1/confirm`, {
      status: 201, wait: held,
      body: { review_id: "r-1", draft_id: "d-1", supplier_gstin: "19ABCDE1234F1ZX", supplier_name: null, doc_number: "SUP-1", doc_date: "2026-07-03", invoice_total: "236.00", line_count: 1, created_at: "2026-11-18T10:00:00Z", received: [{ line_no: 1, product_id: "p-1", created_product: true, price_needed: true }], warnings: [] },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm and add to my products" }));
    await screen.findByRole("button", { name: "Confirm and add to my products", busy: true });
    expect(unload()).toBe(true);
    goToList();
    expect(within(await screen.findByRole("dialog")).getByText(/We're still sending this bill/)).toBeInTheDocument();
    listReplies();
    release();
    expect(await screen.findByLabelText(/Choose a bill for goods you'll sell/)).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(unload()).toBe(false);
  });

  it("Set this invoice aside leaves without asking", async () => {
    await openDraft();
    fireEvent.change(screen.getByLabelText("Invoice number"), { target: { value: "SUP-2" } });
    server.reply(`POST ${B}/purchase-drafts/d-1/discard`, { status: 200, body: draft({ decision: "discarded" }) });
    listReplies();
    fireEvent.click(screen.getByRole("button", { name: "Set this invoice aside" }));
    expect(await screen.findByLabelText(/Choose a bill for goods you'll sell/)).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("review helpers", () => {
  it("reads the reader's date format and leaves anything else blank", () => {
    expect(isoDate("03-07-2026")).toBe("2026-07-03");
    expect(isoDate("2026-07-03")).toBe("");
    expect(isoDate(null)).toBe("");
  });

  it("sends a blank tax column as zero and never works an amount out", () => {
    const { head, lines } = startingState(draft() as never);
    const body = confirmBody(head, lines);
    expect(body.lines[0].igst).toBe("0");
    expect(body.lines[0].cess).toBe("0");
    expect(body.lines[0].taxable_value).toBe("200.00");
  });

  it("offers the description read from the bill as the product name, and a blank one when none was read (#429)", () => {
    const read = draft();
    const named = { ...read, lines: [{ ...read.lines[0], description: "Cotton tee white" }, { ...read.lines[0], id: "l-2", line_no: 2, description: null }] };
    const { head, lines } = startingState(named as never);
    expect(lines.map((l) => l.name)).toEqual(["Cotton tee white", ""]);
    expect(confirmBody(head, lines).lines[0].product_name).toBe("Cotton tee white");
  });
});
