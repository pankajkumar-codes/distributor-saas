import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { emailAddress, mailLink, shareSubject, shareText } from "../../src/screens/invoices/share";
import { fakeApi } from "./fakeApi";

vi.mock("../../src/features", () => ({ FEATURES: { invoicing: true } })); // R2 screens

// Send to customer (#614): WhatsApp or the mail app opens with the message, and the PDF downloads beside it. Made-up data.
const B = "/api/v1/b/b-1";
const live = {
  id: "doc-1", draft_id: "d-1", kind: "invoice", doc_number: "INV/26-11/000007", doc_date: "2026-11-18", doc_total: "1180.00", taxable_total: "1000.00",
  cgst_total: "90.00", sgst_total: "90.00", fy: "2026-27", gstin: "19ABCDE1234F1Z5", supply_class: "B2B", pos_state_code: "19", is_inter_state: false,
  customer_id: "c-1", counterparty_name: "Sharma Traders", due_date: null, utgst: false, igst_total: "0.00", round_off: "0.00",
  finalized_at: "2026-11-18T10:00:00Z", is_practice: false, cancel_reason: null, buyer: { name: "Sharma Traders", gstin: null, address: [], state: null }, ship_to: null,
  place_of_supply: "West Bengal (19)", pos_basis: "delivery", pos_override_reason: null, gross_total: "1000.00", line_discount_total: "0.00",
  invoice_discount: "0.00", charges_total: "0.00", charges_label: null, cess_total: "0.00", stock_movements: 1, pdf: { status: "none" }, original: null,
  reason: null, stock_treatment: null, original_document_id: null, reason_code: null, lines: [], amount_in_words: "One thousand one hundred eighty rupees only",
}; // fmt: skip
const ready = { ...live, pdf: { status: "ready", job_id: "j-1", attempt: 1, url: "https://files.example/inv.pdf" } };
const credit = { invoice_id: "doc-1", doc_number: live.doc_number, is_practice: false, last_date: "2027-11-30", remaining_total: "1180.00", notes: [], reasons: {}, debit_reasons: {}, lines: [] };
const OFF = { status: 200, body: { enabled: false } };
const ON = { status: 200, body: { enabled: true, upi_id: "shop@okhdfc", upi_name: "Vashi Essentials", version: 1 } };

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply("/api/v1/auth/refresh", { status: 200, body: { access_token: "t", expires_in: 3600 } });
  server.reply("/api/v1/me/businesses", { status: 200, body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: null, role: "owner" }] } });
  server.reply(`GET ${B}/documents/doc-1/credit`, { status: 200, body: credit }, { status: 200, body: credit });
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});
const open = (doc: object, settings = OFF) => {
  server.reply(`GET ${B}/payments/settings`, settings, settings, settings, settings);
  server.reply(`GET ${B}/documents/doc-1`, { status: 200, body: doc }, { status: 200, body: ready }, { status: 200, body: ready });
  window.history.replaceState(null, "", "/b/b-1/documents/doc-1");
  render(<App />);
};

describe("the message and the links", () => {
  const doc = { kind: "invoice", doc_number: "INV/26-11/000007", doc_date: "2026-11-18", doc_total: "1180", buyer: "Sharma Traders", business: "Vashi Essentials" };

  it("names the document, its date, total and the business, and the UPI ID only on an invoice", () => {
    expect(shareText(doc)).toBe("Namaste Sharma Traders,\nPlease find attached invoice INV/26-11/000007 dated 18-Nov-2026 for ₹1,180.00 from Vashi Essentials.\nThank you.");
    expect(shareText(doc, "shop@okhdfc")).toContain("from Vashi Essentials. You can pay by UPI to shop@okhdfc.\n");
    expect(shareText({ ...doc, kind: "credit_note", buyer: null }, "shop@okhdfc")).toBe(
      "Namaste,\nPlease find attached credit note INV/26-11/000007 dated 18-Nov-2026 for ₹1,180.00 from Vashi Essentials.\nThank you.",
    );
    expect(shareSubject({ ...doc, kind: "debit_note" })).toBe("Debit note INV/26-11/000007 from Vashi Essentials");
  });

  it("checks an email address and builds the mailto link", () => {
    expect(emailAddress(" accounts@sharma.example ")).toBe("accounts@sharma.example");
    for (const raw of ["sharma", "a@b", "a b@c.in", "a@b.in, c@d.in"]) expect(emailAddress(raw)).toBeNull();
    expect(mailLink("Invoice 7", "Hi & bye\nThanks", "a+b@c.in")).toBe("mailto:a%2Bb@c.in?subject=Invoice%207&body=Hi%20%26%20bye%0AThanks");
    expect(mailLink("S", "B", null)).toBe("mailto:?subject=S&body=B");
  });
});

describe("Send to customer on an issued invoice", () => {
  it("opens WhatsApp and the mail app with the message and downloads the PDF beside them", async () => {
    const clicked: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      clicked.push(this.href);
    });
    server.reply(`POST ${B}/documents/doc-1/pdf`, { status: 202, body: { job_id: "j-1", attempt: 1 } });
    open(live, ON);
    fireEvent.click(await screen.findByRole("button", { name: "Send to customer" }));
    const dialog = screen.getByRole("dialog", { name: "Send to customer" });
    expect(within(dialog).getByLabelText("Message")).toHaveValue(
      "Namaste Sharma Traders,\nPlease find attached invoice INV/26-11/000007 dated 18-Nov-2026 for ₹1,180.00 from Vashi Essentials. You can pay by UPI to shop@okhdfc.\nThank you.",
    );
    fireEvent.change(within(dialog).getByLabelText("WhatsApp number (optional)"), { target: { value: "98765 43210" } });
    const wa = within(dialog).getByRole("link", { name: "Send on WhatsApp" });
    expect(wa.getAttribute("href")).toMatch(/^https:\/\/wa\.me\/919876543210\?text=Namaste%20Sharma%20Traders%2C%0APlease%20find%20attached%20invoice/);
    expect(wa).toHaveAttribute("target", "_blank");
    expect(within(dialog).getByRole("link", { name: "Send by email" }).getAttribute("href")).toMatch(/^mailto:\?subject=Invoice%20INV%2F26-11%2F000007%20from%20Vashi%20Essentials&body=/);
    fireEvent.click(wa);
    await vi.waitFor(() => expect(clicked).toContain("https://files.example/inv.pdf"));
    expect(server.sent.filter((s) => s.method === "POST" && s.path === `${B}/documents/doc-1/pdf`)).toHaveLength(1);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("will not open WhatsApp or email with a number or address that is wrong, and saves neither", async () => {
    open(live);
    fireEvent.click(await screen.findByRole("button", { name: "Send to customer" }));
    const dialog = screen.getByRole("dialog", { name: "Send to customer" });
    fireEvent.change(within(dialog).getByLabelText("WhatsApp number (optional)"), { target: { value: "12345" } });
    fireEvent.change(within(dialog).getByLabelText("Email address (optional)"), { target: { value: "sharma" } });
    expect(within(dialog).getByRole("button", { name: "Send on WhatsApp" })).toBeDisabled();
    expect(within(dialog).getByRole("button", { name: "Send by email" })).toBeDisabled();
    expect(within(dialog).getByText("Enter a 10-digit Indian mobile number, or leave it empty.")).toBeInTheDocument();
    expect(within(dialog).getByText("Enter an email address like name@example.com, or leave it empty.")).toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText("Email address (optional)"), { target: { value: "accounts@sharma.example" } });
    expect(within(dialog).getByRole("link", { name: "Send by email" }).getAttribute("href")).toMatch(/^mailto:accounts@sharma\.example\?subject=/);
    expect(server.sent.filter((s) => s.method !== "GET" && s.path.startsWith(B))).toHaveLength(0); // nothing about the customer sent to Kartaa
  });

  it("is not offered on a practice invoice or a cancelled one, which are not for customers", async () => {
    open({ ...live, is_practice: true, doc_number: "PR-0042" });
    expect(await screen.findByRole("button", { name: "Download practice PDF" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Send to customer" })).toBeNull();
  });

  it("is not offered on a cancelled invoice", async () => {
    open({ ...live, cancel_reason: "duplicate" });
    expect(await screen.findByText(/Cancelled/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Send to customer" })).toBeNull();
  });
});
