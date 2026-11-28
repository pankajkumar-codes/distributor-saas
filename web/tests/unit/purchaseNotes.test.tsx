import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { noteBody } from "../../src/screens/purchases/PurchaseInvoicePage";
import { fakeApi } from "./fakeApi";

vi.mock("../../src/features", () => ({ FEATURES: { invoicing: true } })); // R2 screens

const B = "/api/v1/b/b-1";
const BILL = `${B}/purchase-invoices/r-1`;
const me = (role = "owner") => ({ status: 200, body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: "19ABCDE1234F1Z5", role }] } });
const bill = { review_id: "r-1", draft_id: "d-1", supplier_gstin: "19ABCDE1234F1ZX", supplier_name: "Herbal Basics", doc_number: "HB/2210", doc_date: "2026-10-24", invoice_total: null, line_count: 2, created_at: "2026-10-24T10:00:00Z", purpose: "resale", reverse_charge: false, tax_total: "36.00", received_on: null };
const cn = { id: "n-1", review_id: "r-1", kind: "credit", note_number: "CN-7", note_date: "2026-11-02", taxable_value: "50.00", igst: "0", cgst: "4.50", sgst: "4.50", cess: "0", tax_total: "9.00", created_at: "2026-11-02T10:00:00Z" };

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply("/api/v1/auth/refresh", { status: 200, body: { access_token: "t", expires_in: 3600 } });
  server.reply("/api/v1/me/businesses", me(), me());
});
afterEach(() => vi.unstubAllGlobals());

describe("supplier notes on a purchase bill (#551)", () => {
  it("lists the bill's notes and adds a credit note exactly as typed", async () => {
    server.reply(BILL, { status: 200, body: bill });
    server.reply(`${BILL}/notes`, { status: 200, body: { notes: [] } }, { status: 201, body: cn }, { status: 200, body: { notes: [cn] } });
    window.history.replaceState(null, "", "/b/b-1/purchase-invoices/r-1");
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Invoice HB/2210" })).toBeInTheDocument();
    expect(await screen.findByText("No credit or debit notes on this bill.")).toBeInTheDocument();
    expect(screen.getByText(/never changes your stock/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Note number"), { target: { value: " CN-7 " } });
    fireEvent.change(screen.getByLabelText("Note date"), { target: { value: "2026-11-02" } });
    fireEvent.change(screen.getByLabelText("Taxable value"), { target: { value: "50.00" } });
    fireEvent.change(screen.getByLabelText("CGST"), { target: { value: "4.50" } });
    fireEvent.change(screen.getByLabelText("SGST/UTGST"), { target: { value: "4.50" } });
    fireEvent.click(screen.getByRole("button", { name: "Add the credit note" }));
    expect(await screen.findByText("Credit note CN-7 added.")).toBeInTheDocument();
    const posted = server.sent.find((s) => s.path === `${BILL}/notes` && s.method === "POST");
    expect(posted?.body).toEqual({ kind: "credit", note_number: "CN-7", note_date: "2026-11-02", taxable_value: "50.00", igst: "0", cgst: "4.50", sgst: "4.50", cess: "0" });
    await waitFor(() => expect(screen.getByText("−₹9.00")).toBeInTheDocument());
  });

  it("sends a debit note's blank amounts as zero", () => {
    const body = noteBody({ kind: "debit", number: "DN-1", date: "2026-11-03", amounts: { taxable_value: "10", igst: "", cgst: "0.90", sgst: "0.90", cess: "" } });
    expect(body).toEqual({ kind: "debit", note_number: "DN-1", note_date: "2026-11-03", taxable_value: "10", igst: "0", cgst: "0.90", sgst: "0.90", cess: "0" });
  });
});
