import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { emailAddress, mailLink, pdfFileName, shareSubject, shareText } from "../../src/screens/invoices/share";
import { fakeApi } from "./fakeApi";

vi.mock("../../src/features", () => ({ FEATURES: { invoicing: true } })); // R2 screens

// Send to customer (#614, #793): a phone shares the PDF itself; a computer downloads it, says to attach it, and then opens WhatsApp or
// the mail app with the message. Made-up data.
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
const ready = { ...live, pdf: { status: "ready", job_id: "j-1", attempt: 1, url: "https://files.example/inv.pdf", name: "INV-26-11-000007 Asha Traders.pdf" } };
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

it("names the shared file after the document", () => {
  expect(pdfFileName("INV/26-11/000007")).toBe("INV-26-11-000007.pdf");
  expect(pdfFileName("//")).toBe("invoice.pdf");
});

describe("Send to customer on an issued invoice", () => {
  const start = async () => {
    fireEvent.click(await screen.findByRole("button", { name: "Send to customer" }));
    return screen.getByRole("dialog", { name: "Send to customer" });
  };
  const downloads = () => {
    const clicked: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      clicked.push(this.href);
    });
    return clicked;
  };
  const asked = () => server.sent.filter((s) => s.method === "POST" && s.path === `${B}/documents/doc-1/pdf`);

  it("on a computer downloads the PDF, says to attach it, and only then offers WhatsApp with the message", async () => {
    const clicked = downloads();
    server.reply(`POST ${B}/documents/doc-1/pdf`, { status: 202, body: { job_id: "j-1", attempt: 1 } });
    open(live, ON);
    const dialog = await start();
    expect(within(dialog).getByLabelText("Message")).toHaveValue(
      "Namaste Sharma Traders,\nPlease find attached invoice INV/26-11/000007 dated 18-Nov-2026 for ₹1,180.00 from Vashi Essentials. You can pay by UPI to shop@okhdfc.\nThank you.",
    );
    expect(within(dialog).queryByRole("button", { name: "Share PDF" })).toBeNull();
    fireEvent.change(within(dialog).getByLabelText("WhatsApp number (optional)"), { target: { value: "98765 43210" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Send on WhatsApp" }));
    const note = screen.getByRole("dialog", { name: "Attach the PDF" });
    expect(within(note).getByRole("button", { name: "Open WhatsApp" })).toBeDisabled(); // not before the PDF is here
    expect(await within(note).findByText("Your PDF is downloaded. Attach it in the chat.")).toBeInTheDocument();
    expect(clicked).toEqual(["https://files.example/inv.pdf"]);
    const wa = within(note).getByRole("link", { name: "Open WhatsApp" });
    expect(wa.getAttribute("href")).toMatch(/^https:\/\/wa\.me\/919876543210\?text=Namaste%20Sharma%20Traders%2C%0APlease%20find%20attached%20invoice/);
    expect(wa).toHaveAttribute("target", "_blank");
    fireEvent.click(wa);
    await vi.waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(asked()).toHaveLength(1);
  });

  it("does the same for email, and Back keeps what was typed", async () => {
    downloads();
    server.reply(`POST ${B}/documents/doc-1/pdf`, { status: 202, body: { job_id: "j-1", attempt: 1 } });
    open(live);
    const dialog = await start();
    fireEvent.change(within(dialog).getByLabelText("Email address (optional)"), { target: { value: "accounts@sharma.example" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Send by email" }));
    expect(await screen.findByText("Your PDF is downloaded. Attach it in the email.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open email" }).getAttribute("href")).toMatch(
      /^mailto:accounts@sharma\.example\?subject=Invoice%20INV%2F26-11%2F000007%20from%20Vashi%20Essentials&body=/,
    );
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(screen.getByLabelText("Email address (optional)")).toHaveValue("accounts@sharma.example");
  });

  it("does not offer WhatsApp when the PDF could not be made, and can try again", async () => {
    downloads();
    server.reply(`POST ${B}/documents/doc-1/pdf`, { status: 503 }, { status: 202, body: { job_id: "j-1", attempt: 1 } });
    open(live);
    fireEvent.click(within(await start()).getByRole("button", { name: "Send on WhatsApp" }));
    expect(await screen.findByText("We couldn't get the PDF. Nothing was sent. Try again.")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Open WhatsApp" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("link", { name: "Open WhatsApp" })).toBeInTheDocument();
  });

  describe("on a phone that can share files", () => {
    const share = vi.fn();
    const pdf = { status: 200, body: "pdf", headers: { "Content-Type": "application/pdf" } };
    beforeEach(() => {
      share.mockReset().mockResolvedValue(undefined);
      vi.stubGlobal("matchMedia", (q: string) => ({ matches: q === "(pointer: coarse)", addEventListener: () => {}, removeEventListener: () => {} }));
      Object.assign(navigator, { share, canShare: (d: ShareData) => d.files?.[0]?.type === "application/pdf" });
      server.reply(`POST ${B}/documents/doc-1/pdf`, { status: 202, body: { job_id: "j-1", attempt: 1 } }, { status: 202, body: { job_id: "j-1", attempt: 1 } });
    });
    afterEach(() => {
      Reflect.deleteProperty(navigator, "share");
      Reflect.deleteProperty(navigator, "canShare");
    });

    it("opens the share menu with the PDF and the edited message, and saves nothing to the phone", async () => {
      const clicked = downloads();
      server.reply("/inv.pdf", pdf);
      open(live);
      const dialog = await start();
      fireEvent.change(within(dialog).getByLabelText("Message"), { target: { value: "Your invoice" } });
      await vi.waitFor(() => expect(within(dialog).getByRole("button", { name: "Share PDF" })).toBeEnabled());
      fireEvent.click(within(dialog).getByRole("button", { name: "Share PDF" }));
      const sent = share.mock.calls[0][0] as ShareData;
      expect(sent).toMatchObject({ text: "Your invoice", title: "Invoice INV/26-11/000007 from Vashi Essentials" });
      expect(sent.files?.map((f) => [f.name, f.type])).toEqual([["INV-26-11-000007 Asha Traders.pdf", "application/pdf"]]);
      expect(sent.files?.[0].size).toBeGreaterThan(0);
      await vi.waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
      expect(clicked).toEqual([]);
    });

    it("stays open when the seller closes the share menu", async () => {
      share.mockRejectedValue(new DOMException("closed", "AbortError"));
      server.reply("/inv.pdf", pdf);
      open(live);
      const dialog = await start();
      await vi.waitFor(() => expect(within(dialog).getByRole("button", { name: "Share PDF" })).toBeEnabled());
      fireEvent.click(within(dialog).getByRole("button", { name: "Share PDF" }));
      await Promise.resolve();
      expect(screen.getByRole("button", { name: "Share PDF" })).toBeEnabled();
      expect(screen.queryByText(/share menu didn't work/)).toBeNull();
    });

    it("falls back to the download steps when the PDF can't be read or the menu fails", async () => {
      server.reply("/inv.pdf", { status: 403 });
      open(live);
      await start();
      expect(await screen.findByText("The share menu didn't work this time. Send it from here instead.")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Send on WhatsApp" })).toBeEnabled();
    });

    it("lets the seller type a number for a customer who is not a contact", async () => {
      server.reply("/inv.pdf", pdf);
      open(live);
      fireEvent.click(within(await start()).getByRole("button", { name: "Type a number or email" }));
      expect(screen.getByLabelText("WhatsApp number (optional)")).toBeInTheDocument();
      expect(screen.queryByText(/share menu didn't work/)).toBeNull();
    });
  });

  it("names a line's discount as the discount, not as a second taxable value (#792)", async () => {
    const line = { no: 1, description: "Hair masque", hsn: "330590", quantity: "1", uqc: "PCS", unit_price: "762.71", discount: "381.35", taxable: "381.36", taxes: [], total: "381.36" };
    open({ ...live, lines: [line] });
    const cell = (await screen.findByText("Discount ₹381.35")).closest("td");
    expect(cell).toHaveTextContent("₹381.36Discount ₹381.35");
    expect(screen.queryByText(/after discount/)).toBeNull();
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
    expect(within(dialog).getByRole("button", { name: "Send by email" })).toBeEnabled();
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
