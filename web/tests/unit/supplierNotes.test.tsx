import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { blankNote, noteWithoutBillBody } from "../../src/screens/purchases/NoteForm";
import { fakeApi } from "./fakeApi";

vi.mock("../../src/features", () => ({ FEATURES: { invoicing: true } })); // R2 screens

const B = "/api/v1/b/b-1";
const me = (role = "owner") => ({ status: 200, body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: "19ABCDE1234F1Z5", role }] } });
const AMAZON = "29AAICA3918J1ZE";
const note = (over: Record<string, unknown> = {}) => ({
  id: "n-1", review_id: null, kind: "credit", note_number: "XX-C-1", note_date: "2026-10-31", taxable_value: "51.00", igst: "9.18", cgst: "0", sgst: "0",
  cess: "0", tax_total: "9.18", created_at: "2026-10-31T10:00:00Z", supplier_gstin: AMAZON, supplier_name: null, doc_number: null, doc_date: null,
  purpose: "business_use", reverse_charge: false, draft_id: null, ...over,
});
const draft = (over: Record<string, unknown> = {}) => ({
  id: "d-1", file_id: "f-1", file_name: "cn.pdf", ordinal: 1, reader: "pdf_text_v1", pages: [1, 2], doc_type: "Credit note", supplier_gstin: AMAZON,
  supplier_name: null, doc_number: "XX-C-1", doc_date: "31-10-2026", invoice_total: null, unclear: ["lines"], decision: null, purpose: "business_use",
  lines: [{ id: "l-1", line_no: 1, page: 1, hsn: null, quantity: null, unit: null, taxable_value: "51.00", gst_rate: "18", igst: "9.18", cgst: null, sgst: null, cess: null, unclear: [] }],
  ...over,
});

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply("/api/v1/auth/refresh", { status: 200, body: { access_token: "t", expires_in: 3600 } });
  server.reply("/api/v1/me/businesses", me(), me());
});
afterEach(() => vi.unstubAllGlobals());

const open = (path: string) => {
  window.history.replaceState(null, "", path);
  render(<App />);
};

describe("supplier notes without a bill in Kartaa (#890)", () => {
  it("lists every note and adds one with its own supplier and section, exactly as typed", async () => {
    const onBill = note({ id: "n-2", review_id: "r-1", note_number: "CN-7", doc_number: "HB/2210", purpose: "resale", supplier_name: "Herbal Basics" });
    server.reply(`${B}/purchase-notes`, { status: 200, body: { notes: [onBill], has_more: false } }, { status: 201, body: note() }, {
      status: 200, body: { notes: [note(), onBill], has_more: false },
    });
    open("/b/b-1/purchase-notes");
    expect(await screen.findByRole("heading", { level: 1, name: "Supplier notes" })).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "HB/2210" })).toHaveAttribute("href", "/b/b-1/purchase-invoices/r-1");
    fireEvent.change(screen.getByLabelText("Supplier GSTIN"), { target: { value: ` ${AMAZON} ` } });
    fireEvent.change(screen.getByLabelText("Note number"), { target: { value: "XX-C-1" } });
    fireEvent.change(screen.getByLabelText("Note date"), { target: { value: "2026-10-31" } });
    fireEvent.change(screen.getByLabelText("Taxable value"), { target: { value: "51.00" } });
    fireEvent.change(screen.getByLabelText("IGST"), { target: { value: "9.18" } });
    fireEvent.click(screen.getByRole("button", { name: "Add the credit note" }));
    expect(await screen.findByText("Credit note XX-C-1 added.")).toBeInTheDocument();
    const posted = server.sent.find((s) => s.path === `${B}/purchase-notes` && s.method === "POST");
    expect(posted?.body).toEqual({
      kind: "credit", supplier_gstin: AMAZON, supplier_name: null, note_number: "XX-C-1", note_date: "2026-10-31", original_number: null, original_date: null,
      purpose: "business_use", reverse_charge: false, taxable_value: "51.00", igst: "9.18", cgst: "0", sgst: "0", cess: "0",
    });
    await waitFor(() => expect(screen.getByText("No bill in Kartaa")).toBeInTheDocument());
  });

  it("is linked from Purchase invoices", async () => {
    server.reply(`${B}/purchase-files`, { status: 200, body: { files: [], has_more: false } });
    server.reply(`${B}/purchase-drafts`, { status: 200, body: { drafts: [], has_more: false } }, { status: 200, body: { drafts: [], has_more: false } });
    server.reply(`${B}/purchase-invoices`, { status: 200, body: { invoices: [], has_more: false } });
    open("/b/b-1/purchases");
    expect(await screen.findByRole("link", { name: "Supplier notes" })).toHaveAttribute("href", "/b/b-1/purchase-notes");
  });

  it("opens an uploaded credit note as a note, filled in from what was read, and records it", async () => {
    server.reply(`${B}/purchase-drafts/d-1`, { status: 200, body: draft({ original_number: "XX-R-7" }) });
    server.reply(`${B}/purchase-drafts/d-1/note`, { status: 201, body: note({ draft_id: "d-1" }) });
    open("/b/b-1/purchases/d-1");
    expect(await screen.findByLabelText("Note number")).toHaveValue("XX-C-1");
    expect(screen.getByLabelText("Note date")).toHaveValue("2026-10-31");
    expect(screen.getByLabelText("Taxable value")).toHaveValue("51.00");
    expect(screen.getByLabelText("IGST")).toHaveValue("9.18");
    expect(screen.getByLabelText("Original invoice number (optional)")).toHaveValue("XX-R-7"); // #965: as the note prints it
    fireEvent.click(screen.getByRole("button", { name: "Record this credit note" }));
    expect(await screen.findByText(/Credit note XX-C-1 recorded\. Invoice XX-R-7 isn't in Kartaa, so the note is kept on its own\./)).toBeInTheDocument();
    const posted = server.sent.find((s) => s.path === `${B}/purchase-drafts/d-1/note`);
    expect(posted?.body).toMatchObject({ kind: "credit", supplier_gstin: AMAZON, note_number: "XX-C-1", original_number: "XX-R-7", purpose: "business_use", taxable_value: "51.00", igst: "9.18" });
    expect(screen.getByRole("button", { name: "Record this credit note" })).toBeDisabled();
  });

  it("lets a bill be switched to a note and back before anything is recorded", async () => {
    server.reply(`${B}/purchase-drafts/d-1`, { status: 200, body: draft({ doc_type: "Invoice" }) });
    server.reply(`${B}/products`, { status: 200, body: { items: [], has_more: false } });
    open("/b/b-1/purchases/d-1");
    fireEvent.click(await screen.findByRole("button", { name: "It's a credit or debit note" }));
    expect(screen.getByRole("button", { name: "Record this credit note" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "It's a bill, not a note" }));
    expect(screen.getByRole("button", { name: "Confirm this bill" })).toBeInTheDocument();
  });

  it("shows a file already recorded as a note, and nothing can change", async () => {
    server.reply(`${B}/purchase-drafts/d-1`, { status: 200, body: draft({ decision: "noted" }) });
    open("/b/b-1/purchases/d-1");
    expect(await screen.findByText("This file was recorded as a supplier note. It can't be changed.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Record this credit note" })).toBeDisabled();
  });

  it("sends blank optional fields as null and blank amounts as zero", () => {
    const body = noteWithoutBillBody(blankNote({ kind: "debit", gstin: AMAZON, number: "D-1", date: "2026-11-03", original: " INV-9 ", purpose: "resale", reverseCharge: true }));
    expect(body).toMatchObject({ kind: "debit", original_number: "INV-9", original_date: null, supplier_name: null, purpose: "resale", reverse_charge: true, taxable_value: "0", igst: "0" });
  });
});
