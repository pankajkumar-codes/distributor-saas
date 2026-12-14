import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { invoiceBody, monthName, startingState } from "../../src/screens/ownai/OwnAiReviewPage";
import { fakeApi } from "./fakeApi";

const REFRESH = "/api/v1/auth/refresh";
const ME = "/api/v1/me/businesses";
const B = "/api/v1/b/b-1";
const OWN = "19ABCDE1234F1Z5";
const me = (role = "owner") => ({ status: 200, body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: OWN, role }] } });
const draft = (over: Record<string, unknown> = {}) => ({
  id: "d-1", file_id: "f-1", file_name: "inv.jpg", ordinal: 1, reader: "ai_bedrock_v1", practice: false, skip_reason: null, skip_message: null,
  pages: [1], doc_type: "Invoice", seller_gstin: null, doc_number: "OUT-7", doc_date: "05-10-2026", original_number: null, buyer_gstin: null,
  place_of_supply: "West Bengal", invoice_total: "1180.00", unclear: ["seller_gstin"], decision: null, created_at: "2026-10-05T10:00:00Z",
  lines: [{ page: 1, description: "Cotton tee", hsn: "61091000", quantity: "10", unit: "PCS", taxable_value: "1000.00", gst_rate: "18", igst: null, cgst: "90.00", sgst: "90.00", cess: null, unclear: [] }],
  ...over,
});
const clean = { status: 200, body: { findings: [], blocked: false, differences: false, return_month: "2026-10" } };
const differs = {
  status: 200,
  body: {
    findings: [{ code: "total_differs", level: "difference", message: "The lines add up to 1180.00, but the invoice total is 1200.00.", line_no: null, field: "invoice_total" }],
    blocked: false, differences: true, return_month: "2026-10",
  },
};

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

describe("own invoices read by AI (#732)", () => {
  it("starts from what was read and sends exactly what is on the screen", () => {
    const { head, lines } = startingState(draft() as never);
    expect(head).toMatchObject({ docType: "Invoice", number: "OUT-7", date: "2026-10-05", place: "West Bengal", total: "1180.00" });
    const body = invoiceBody({ ...head, buyer: " " }, lines);
    expect(body).toMatchObject({ doc_number: "OUT-7", doc_date: "2026-10-05", buyer_gstin: null, original_number: null });
    expect(body.lines[0]).toEqual({ hsn: "61091000", quantity: "10", unit: "PCS", taxable_value: "1000.00", gst_rate: "18", igst: "0", cgst: "90.00", sgst: "90.00", cess: "0" });
    expect(monthName("2026-10")).toBe("Oct 2026");
  });

  it("says a draft was read by AI and adds the invoice to the return once confirmed", async () => {
    server.reply(`${B}/own-ai-drafts/d-1`, { status: 200, body: draft() });
    server.reply(`POST ${B}/own-ai-drafts/d-1/check`, clean, clean, clean);
    server.reply(`POST ${B}/own-ai-drafts/d-1/confirm`, { status: 201, body: { review_id: "r-1", draft_id: "d-1", run_id: "run-1", documents: 1, lines: 1, return_month: "2026-10" } });
    open("/b/b-1/uploads/ai/d-1");
    expect(await screen.findByText(/Read by AI from your file/)).toBeInTheDocument();
    expect(await screen.findByText(/Goes into: your GSTR-1 for Oct 2026/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Confirm and add to my return" }));
    expect(await screen.findByText(/Added to your return for Oct 2026/)).toBeInTheDocument();
    const sent = server.sent.find((s) => s.method === "POST" && s.path === `${B}/own-ai-drafts/d-1/confirm`);
    expect(sent?.body).toMatchObject({ doc_number: "OUT-7", amounts_as_printed: false });
  });

  it("needs the seller's tick before confirming amounts that don't add up", async () => {
    server.reply(`${B}/own-ai-drafts/d-1`, { status: 200, body: draft({ invoice_total: "1200.00" }) });
    server.reply(`POST ${B}/own-ai-drafts/d-1/check`, differs, differs, differs);
    open("/b/b-1/uploads/ai/d-1");
    expect(await screen.findByText(/but the invoice total is 1200.00/)).toBeInTheDocument();
    const button = screen.getByRole("button", { name: "Confirm and add to my return" });
    expect(button).toBeDisabled();
    fireEvent.click(screen.getByLabelText("The invoice really shows these amounts"));
    await waitFor(() => expect(button).toBeEnabled());
  });

  it("warns when the invoice shows another seller's GSTIN", async () => {
    server.reply(`${B}/own-ai-drafts/d-1`, { status: 200, body: draft({ seller_gstin: "29ABCDE1234F1Z5", unclear: [] }) });
    server.reply(`POST ${B}/own-ai-drafts/d-1/check`, clean, clean);
    open("/b/b-1/uploads/ai/d-1");
    expect(await screen.findByText(/shows seller GSTIN 29ABCDE1234F1Z5, not yours/)).toBeInTheDocument();
  });

  it("explains a draft AI did not read, to type in", async () => {
    server.reply(`${B}/own-ai-drafts/d-1`, {
      status: 200,
      body: draft({ reader: "none", lines: [], doc_number: null, skip_reason: "daily_reads_used", skip_message: "Your AI reading limit for today is used up. Type the invoice in, or try again tomorrow." }),
    });
    open("/b/b-1/uploads/ai/d-1");
    expect(await screen.findByText(/AI reading limit for today is used up/)).toBeInTheDocument();
    expect(screen.getByLabelText("HSN, line 1")).toHaveValue("");
  });
});
