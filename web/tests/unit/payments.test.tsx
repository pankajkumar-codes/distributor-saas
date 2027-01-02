import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { resetFormKeysForTests } from "../../src/kit/formKey";
import { reminderText, whatsappLink, whatsappNumber } from "../../src/screens/payments/reminder";
import { fakeApi } from "./fakeApi";

// Payments received, money owed, reminders and the UPI settings (#599, mocks payments-v1). Made-up data.
const B = "/api/v1/b/b-1";
const invoice = {
  id: "doc-1", draft_id: "d-1", kind: "invoice", doc_number: "PR-0042", doc_date: "2026-11-18", doc_total: "1180.00", taxable_total: "1000.00",
  cgst_total: "90.00", sgst_total: "90.00", fy: "2026-27", gstin: "19ABCDE1234F1Z5", supply_class: "B2B", pos_state_code: "19", is_inter_state: false,
  customer_id: "c-1", counterparty_name: "Sharma Traders", due_date: "2026-12-03", utgst: false, igst_total: "0.00", round_off: "0.00",
  finalized_at: "2026-11-18T10:00:00Z", is_practice: true, buyer: { name: "Sharma Traders", gstin: null, address: [], state: null }, ship_to: null,
  place_of_supply: "West Bengal (19)", pos_basis: "delivery", pos_override_reason: null, gross_total: "1000.00", line_discount_total: "0.00",
  invoice_discount: "0.00", charges_total: "0.00", charges_label: null, cess_total: "0.00", stock_movements: 1, pdf: { status: "none" }, original: null,
  reason: null, stock_treatment: null, original_document_id: null, reason_code: null, lines: [], amount_in_words: "One thousand one hundred eighty rupees only",
}; // fmt: skip
const credit = { invoice_id: "doc-1", doc_number: "PR-0042", is_practice: true, last_date: "2027-11-30", remaining_total: "1180.00", notes: [], reasons: {}, debit_reasons: {}, lines: [] };
const money = (over = {}) => ({
  document_id: "doc-1", doc_number: "PR-0042", doc_date: "2026-11-18", is_practice: true, total: "1180.00", credited: "0.00", debited: "0.00",
  received: "500.00", balance: "680.00", status: "part_paid", due_on: "2026-12-03", overdue_days: 3,
  payments: [{ id: "p-1", amount: "500.00", received_on: "2026-11-25", mode: "upi", mode_label: "UPI", reference: "UTR 1", note: null,
    recorded_at: "2026-11-25T10:00:00Z", removed: false, removed_reason: null, removed_at: null }],
  ...over,
}); // fmt: skip
const ON = { status: 200, body: { enabled: true, upi_id: "shop@okhdfc", upi_name: "Vashi Essentials", version: 1 } };
const OFF = { status: 200, body: { enabled: false } };

let server: ReturnType<typeof fakeApi>;
const as = (role: string) => {
  server = fakeApi();
  server.reply("/api/v1/auth/refresh", { status: 200, body: { access_token: "t", expires_in: 3600 } });
  server.reply("/api/v1/me/businesses", { status: 200, body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: null, role }] } });
};
beforeEach(() => {
  resetSessionForTests();
  resetFormKeysForTests();
  as("owner");
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});
const go = (path: string) => {
  window.history.replaceState(null, "", path);
  render(<App />);
};

describe("the reminder message (W-1 to W-3)", () => {
  it("lists each invoice with its balance and lateness, and the UPI ID", () => {
    const text = reminderText({
      customer: "Gupta Traders", business: "Demo Traders", owed: "9240", upiId: "demo@okhdfc",
      invoices: [{ doc_number: "INV/26-08/000003", doc_date: "2026-08-24", due_on: "2026-08-24", balance: "3000", overdue_days: 104 },
        { doc_number: "INV/26-12/000011", doc_date: "2026-12-01", due_on: "2026-12-16", balance: "6240.00", overdue_days: 0 }],
    }); // fmt: skip
    expect(text).toBe(
      "Namaste Gupta Traders, this is a friendly reminder from Demo Traders. 2 invoices for ₹9,240.00 are due:\n" +
        "- INV/26-08/000003 dated 24-Aug-2026: ₹3,000.00 (104 days overdue)\n" +
        "- INV/26-12/000011 dated 01-Dec-2026: ₹6,240.00 (due 16-Dec-2026)\n" +
        "You can pay by UPI to demo@okhdfc. Thank you.",
    );
  });

  it("takes an Indian mobile number in any usual form and builds the wa.me link", () => {
    for (const raw of ["98765 43210", "+91 98765-43210", "919876543210", "09876543210"]) expect(whatsappNumber(raw)).toBe("919876543210");
    for (const raw of ["12345", "5876543210", "98765432101"]) expect(whatsappNumber(raw)).toBeNull();
    expect(whatsappLink("Hi & bye", "919876543210")).toBe("https://wa.me/919876543210?text=Hi%20%26%20bye");
    expect(whatsappLink("Hi", null)).toBe("https://wa.me/?text=Hi");
  });
});

describe("with the switch off nothing new shows", () => {
  it("has no Money owed link, no Payments panel and no Payment column", async () => {
    server.reply(`GET ${B}/payments/settings`, OFF, OFF, OFF);
    server.reply(`GET ${B}/documents/doc-1`, { status: 200, body: invoice });
    server.reply(`GET ${B}/documents/doc-1/credit`, { status: 200, body: credit });
    go("/b/b-1/documents/doc-1");
    expect(await screen.findByRole("button", { name: "Download practice PDF" })).toBeInTheDocument();
    await waitFor(() => expect(server.paths()).toContain(`${B}/payments/settings`));
    expect(screen.queryByRole("link", { name: "Money owed" })).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Payments" })).not.toBeInTheDocument();
    expect(server.paths()).not.toContain(`${B}/documents/doc-1/payments`);
  });

  it("answers Money owed with the not-found page", async () => {
    server.reply(`GET ${B}/payments/settings`, OFF, OFF);
    go("/b/b-1/receivables");
    expect(await screen.findByText(/page not found|can't find|couldn't find/i)).toBeInTheDocument();
    expect(server.paths()).not.toContain(`${B}/receivables`);
  });
});

describe("with the switch on", () => {
  it("shows the Payments panel and records a payment, with a new key after a refusal", async () => {
    server.reply(`GET ${B}/payments/settings`, ON, ON, ON);
    server.reply(`GET ${B}/documents/doc-1`, { status: 200, body: invoice });
    server.reply(`GET ${B}/documents/doc-1/credit`, { status: 200, body: credit });
    server.reply(`GET ${B}/documents/doc-1/payments`, { status: 200, body: money() });
    server.reply(`POST ${B}/documents/doc-1/payments`,
      { status: 409, body: { error: { code: "more_than_due", message: "That is more than the balance due of Rs 680.00", field: "amount", fix: "Enter Rs 680.00 or less" } } },
      { status: 201, body: money({ received: "1180.00", balance: "0.00", status: "paid", overdue_days: 0 }) }); // fmt: skip
    go("/b/b-1/documents/doc-1");
    const panel = await screen.findByRole("region", { name: "Payments" });
    expect(within(panel).getByText("Overdue 3 days")).toBeInTheDocument();
    expect(panel).toHaveTextContent(/Balance due\s*₹680.00/);
    expect(panel).toHaveTextContent("UTR 1");
    expect(await screen.findByRole("link", { name: "Money owed" })).toHaveAttribute("href", "/b/b-1/receivables");
    fireEvent.click(within(panel).getByRole("button", { name: "Record payment" }));
    const dialog = await screen.findByRole("dialog", { name: "Record payment for PR-0042" });
    const amount = within(dialog).getByRole("textbox", { name: "Amount received (₹)" });
    expect(amount).toHaveValue("680.00");
    fireEvent.change(amount, { target: { value: "700" } });
    fireEvent.click(within(dialog).getByRole("radio", { name: "Cash" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Save payment" }));
    expect(await within(dialog).findByText(/more than the balance due of Rs 680.00. Enter Rs 680.00 or less/)).toBeInTheDocument();
    fireEvent.change(amount, { target: { value: "680.00" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save payment" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(await screen.findByText("Paid")).toBeInTheDocument();
    const posts = server.sent.filter((s) => s.method === "POST" && s.path === `${B}/documents/doc-1/payments`);
    expect(posts.map((p) => p.body)).toEqual([
      expect.objectContaining({ amount: "700", mode: "cash" }),
      expect.objectContaining({ amount: "680.00", mode: "cash" }),
    ]);
    // The refusal saved nothing, so the edited retry is a new request with a new key (a reused one would be idempotency_mismatch).
    expect(posts[0].headers.get("Idempotency-Key")).not.toBe(posts[1].headers.get("Idempotency-Key"));
  });

  it("opens WhatsApp with the reminder and the typed number", async () => {
    server.reply(`GET ${B}/payments/settings`, ON, ON, ON);
    server.reply(`GET ${B}/documents/doc-1`, { status: 200, body: invoice });
    server.reply(`GET ${B}/documents/doc-1/credit`, { status: 200, body: credit });
    server.reply(`GET ${B}/documents/doc-1/payments`, { status: 200, body: money() });
    go("/b/b-1/documents/doc-1");
    const panel = await screen.findByRole("region", { name: "Payments" });
    fireEvent.click(within(panel).getByRole("button", { name: "Send reminder" }));
    const dialog = await screen.findByRole("dialog", { name: "Send a reminder on WhatsApp" });
    expect(within(dialog).getByRole("textbox", { name: "Message" })).toHaveValue(
      "Namaste Sharma Traders, this is a friendly reminder from Vashi Essentials. 1 invoice for ₹680.00 is due:\n" +
        "- PR-0042 dated 18-Nov-2026: ₹680.00 (3 days overdue)\nYou can pay by UPI to shop@okhdfc. Thank you.",
    );
    fireEvent.change(within(dialog).getByRole("textbox", { name: "WhatsApp number (optional)" }), { target: { value: "12" } });
    expect(within(dialog).getByRole("button", { name: "Open WhatsApp" })).toBeDisabled();
    fireEvent.change(within(dialog).getByRole("textbox", { name: "WhatsApp number (optional)" }), { target: { value: "98765 43210" } });
    expect(within(dialog).getByRole("link", { name: "Open WhatsApp" }).getAttribute("href")).toMatch(/^https:\/\/wa\.me\/919876543210\?text=Namaste%20Sharma/);
  });

  it("lets the CA read payments but not record them", async () => {
    as("ca");
    server.reply(`GET ${B}/payments/settings`, ON, ON, ON);
    server.reply(`GET ${B}/documents/doc-1`, { status: 200, body: invoice });
    server.reply(`GET ${B}/documents/doc-1/credit`, { status: 200, body: credit });
    server.reply(`GET ${B}/documents/doc-1/payments`, { status: 200, body: money() });
    go("/b/b-1/documents/doc-1");
    const panel = await screen.findByRole("region", { name: "Payments" });
    expect(panel).toHaveTextContent("₹680.00");
    expect(within(panel).queryByRole("button", { name: "Record payment" })).not.toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: "Remove" })).not.toBeInTheDocument();
  });

  it("lists money owed by customer, most overdue first, and a customer's open invoices", async () => {
    server.reply(`GET ${B}/payments/settings`, ON, ON, ON, ON);
    server.reply(`GET ${B}/receivables`, { status: 200, body: {
      today: "2026-12-06", total: "1880.00", overdue: "680.00", open_invoices: 2, overdue_invoices: 1,
      buckets: { not_due: "1200.00", d1_30: "680.00", d31_60: "0.00", d61_90: "0.00", d90_plus: "0.00" },
      customers: [{ customer_id: "c-1", name: "Sharma Traders", gstin: "19AAAAA0000A1Z5", open_invoices: 1, owed: "680.00", overdue: "680.00", oldest_overdue_days: 3, practice: true },
        { customer_id: null, name: null, gstin: null, open_invoices: 1, owed: "1200.00", overdue: "0.00", oldest_overdue_days: 0, practice: false }],
      customer_count: 30, has_more: true,
    } }); // fmt: skip
    server.reply(`GET ${B}/receivables/invoices`, { status: 200, body: { customer_id: "c-1", name: "Sharma Traders", gstin: "19AAAAA0000A1Z5", owed: "680.00",
      invoices: [{ document_id: "doc-1", doc_number: "PR-0042", doc_date: "2026-11-18", due_on: "2026-12-03", is_practice: true, total: "1180.00", received: "500.00", balance: "680.00", overdue_days: 3 }] } }); // fmt: skip
    go("/b/b-1/receivables");
    expect(await screen.findByRole("heading", { name: "Money owed" })).toBeInTheDocument();
    const rows = await screen.findAllByRole("row");
    expect(rows[1]).toHaveTextContent(/Sharma Traders.*3 days.*₹680.00/);
    expect(rows[2]).toHaveTextContent(/Cash sales.*not due.*₹1,200.00/);
    expect(screen.getByText("₹1,880.00")).toBeInTheDocument();
    expect(screen.getByText("2 invoices, 30 customers")).toBeInTheDocument(); // everyone, not the page
    expect(screen.getByRole("columnheader", { name: "Overdue" })).toHaveAttribute("aria-sort", "descending");
    fireEvent.click(screen.getByRole("link", { name: "Sharma Traders" }));
    expect(await screen.findByRole("heading", { name: /Sharma Traders owes ₹680.00/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "PR-0042" })).toHaveAttribute("href", "/b/b-1/documents/doc-1");
    expect(screen.getByText("3 days late")).toBeInTheDocument();
    const q = server.sent.find((s) => s.path === `${B}/receivables/invoices`)!;
    expect(new URL(q.url).searchParams.get("customer_id")).toBe("c-1");
  });

  it("saves the UPI ID in Settings, Payments", async () => {
    server.reply(`GET ${B}/payments/settings`, ON, ON, ON);
    server.reply(`PUT ${B}/payments/settings`, { status: 200, body: { enabled: true, upi_id: "new@okicici", upi_name: "Vashi", version: 2 } });
    go("/b/b-1/settings/payments");
    const id = await screen.findByRole("textbox", { name: "Your UPI ID" });
    await waitFor(() => expect(id).toHaveValue("shop@okhdfc"));
    fireEvent.change(id, { target: { value: "new@okicici" } });
    fireEvent.change(screen.getByRole("textbox", { name: "Name the buyer sees when paying" }), { target: { value: "Vashi" } });
    fireEvent.click(screen.getByRole("button", { name: "Save UPI details" }));
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
    const put = server.sent.find((s) => s.method === "PUT")!;
    expect(put.body).toEqual({ upi_id: "new@okicici", upi_name: "Vashi", version: 1 });
  });

  describe("the bank details (#990)", () => {
    const ACCOUNT = { position: 1, account_name: "Vashi Essentials", account_number: "001234567890", ifsc: "ABCD0123456", bank_name: "Test Bank", branch: null, account_type: null, version: 1 };
    const withBank = (...bank_accounts: object[]) => ({ status: 200, body: { ...ON.body, bank_accounts } });
    const box = (name: string) => screen.getByRole("textbox", { name });
    const type = (name: string, value: string) => fireEvent.change(box(name), { target: { value } });

    it("says what is missing, then shows the tidied details to check, then saves them", async () => {
      server.reply(`GET ${B}/payments/settings`, withBank());
      server.reply(`PUT ${B}/payments/bank-accounts/1`, withBank(ACCOUNT));
      go("/b/b-1/settings/payments");
      fireEvent.click(await screen.findByRole("button", { name: "Save bank details" }));
      expect(screen.queryByRole("dialog")).toBeNull();
      for (const name of ["Account name", "Account number", "IFSC", "Bank name"]) expect(box(name)).toBeInvalid();
      type("Account name", " Vashi  Essentials ");
      type("Account number", "0012 3456-7890");
      type("IFSC", "abcd0123456");
      type("Bank name", "Test Bank");
      type("Your UPI ID", "half@typed");
      fireEvent.click(screen.getByRole("button", { name: "Save bank details" }));
      const dialog = screen.getByRole("dialog", { name: "Print these bank details on your invoices?" });
      for (const words of ["Account name: Vashi Essentials", "Account number: 001234567890", "IFSC: ABCD0123456", "Bank: Test Bank"])
        expect(within(dialog).getByText(words)).toBeInTheDocument();
      expect(server.sent.some((s) => s.method === "PUT")).toBe(false);
      fireEvent.click(within(dialog).getByRole("button", { name: "Yes, print them" }));
      expect(await screen.findByText("Saved.")).toBeInTheDocument();
      expect(server.sent.find((s) => s.method === "PUT")!.body).toEqual({
        account_name: "Vashi Essentials", account_number: "001234567890", ifsc: "ABCD0123456", bank_name: "Test Bank", branch: null, account_type: null, version: 0,
      }); // fmt: skip
      expect(box("Your UPI ID")).toHaveValue("half@typed"); // the other panel keeps what is being typed
    });

    it("shows the server's refusal beside its field", async () => {
      server.reply(`GET ${B}/payments/settings`, withBank(ACCOUNT));
      server.reply(`PUT ${B}/payments/bank-accounts/1`, { status: 422, body: { error: { code: "ifsc_invalid", message: "Enter the 11-character IFSC", field: "ifsc" } } });
      go("/b/b-1/settings/payments");
      await waitFor(() => expect(box("IFSC")).toHaveValue("ABCD0123456"));
      fireEvent.click(screen.getByRole("button", { name: "Save bank details" }));
      fireEvent.click(screen.getByRole("button", { name: "Yes, print them" }));
      expect(await screen.findByText("Enter the 11-character IFSC")).toBeInTheDocument();
      expect(box("IFSC")).toBeInvalid();
    });

    it("removes them after asking and empties the form", async () => {
      server.reply(`GET ${B}/payments/settings`, withBank(ACCOUNT));
      server.reply(`DELETE ${B}/payments/bank-accounts/1`, withBank());
      go("/b/b-1/settings/payments");
      fireEvent.click(await screen.findByRole("button", { name: "Remove bank details" }));
      expect(screen.getByText("Invoices already issued keep their bank details.")).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Yes, remove them" }));
      expect(await screen.findByText("Removed.")).toBeInTheDocument();
      await waitFor(() => expect(box("Account number")).toHaveValue("")); // the query cache tells the page a tick later
      expect(screen.queryByRole("button", { name: "Remove bank details" })).toBeNull();
    });
  });
});
