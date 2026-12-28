import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { IMS, STATUS, periodName } from "../../src/screens/gstr2b/Gstr2bPage";
import { fakeApi } from "./fakeApi";

vi.mock("../../src/features", () => ({ FEATURES: { invoicing: true } })); // R2 screens

// GSTR-2B matching (#597): made-up GSTINs and figures only.
const REFRESH = "/api/v1/auth/refresh";
const ME = "/api/v1/me/businesses";
const B = "/api/v1/b/b-1";
const me = (role = "owner") => ({ status: 200, body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: "19AAAAA0000A1Z5", role }] } });
const amounts = (taxable: string, cgst: string, igst = "0") => {
  const tax = (Number(cgst) * 2 + Number(igst)).toFixed(2); // test data only
  return { taxable_value: taxable, igst, cgst, sgst: cgst, cess: "0", tax };
};
const file = (over: Record<string, unknown> = {}) => ({
  id: "f-1", file_name: "gstr2b_072026.json", status: "read", reject_reason: null, reject_message: null, period: "2026-07",
  generated_on: "2026-08-14", record_count: 3, other_counts: { impg: 1 }, created_at: "2026-08-15T05:00:00Z", ...over,
});
const record = (doc_number: string, over: Record<string, unknown> = {}) => ({
  position: 1, section: "b2b", doc_type: "invoice", supplier_gstin: "19DEMOS1111S1Z1", supplier_name: "Sample Supplier One",
  doc_number, original_number: null, doc_date: "2026-07-03", reverse_charge: false, itc_available: true, itc_reason: null,
  supplier_period: "2026-07", supplier_filed_on: "2026-08-11", amounts: amounts("300.00", "27.00"), ...over,
});
const billOf = (number: string, a = amounts("300.00", "27.00")) => ({
  kind: "bill", review_id: `r-${number}`, supplier_gstin: "19DEMOS1111S1Z1", supplier_name: "Sample Supplier One", number,
  doc_date: "2026-07-03", reverse_charge: false, amounts: a,
});
const report = {
  period: "2026-07", file: file(), replaced: [],
  counts: { matched: 1, need_a_look: 2, only_in_2b: 1, missing: 1 }, at_risk: "60.00",
  results: [
    { record: record("SUP-1"), status: "matched", ims: "accept", bill: billOf("SUP-1"), differs: [], at_risk: "0" },
    { record: record("SUP-2", { position: 2 }), status: "amounts_differ", ims: "accept_lower", bill: billOf("SUP-2", amounts("300.00", "30.00")), differs: ["cgst", "sgst"], at_risk: "6.00" },
    { record: record("SUP-3", { position: 3, reverse_charge: true }), status: "only_in_2b", ims: "no_ims_rcm", bill: null, differs: [], at_risk: "0" },
  ],
  missing: [billOf("OLD-1", amounts("300.00", "27.00"))],
};
const overview = { status: 200, body: { periods: [{ period: "2026-07", file: file(), replaced: 1 }], files: [file()] } };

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

describe("GSTR-2B matching", () => {
  const noFiles = { status: 200, body: { files: [], has_more: false } };
  const noDrafts = { status: 200, body: { drafts: [], has_more: false } };
  const noInvoices = { status: 200, body: { invoices: [], has_more: false } };

  it("shows no link on Purchase invoices while the switch is off (the server's 404)", async () => {
    server.reply(`${B}/purchase-files`, noFiles);
    server.reply(`${B}/purchase-drafts`, noDrafts, noDrafts);
    server.reply(`${B}/purchase-invoices`, noInvoices);
    server.reply(`${B}/gstr2b`, { status: 404, body: { error: { code: "not_found", message: "Not found" } } });
    open("/b/b-1/purchases");
    expect(await screen.findByLabelText(/Choose a bill for goods you'll sell/)).toBeInTheDocument();
    await screen.findByText("Purchase invoices", { selector: "h1" });
    expect(screen.queryByRole("link", { name: "Match with GSTR-2B" })).toBeNull();
  });

  it("links from Purchase invoices when the switch is on", async () => {
    server.reply(`${B}/purchase-files`, noFiles);
    server.reply(`${B}/purchase-drafts`, noDrafts, noDrafts);
    server.reply(`${B}/purchase-invoices`, noInvoices);
    server.reply(`${B}/gstr2b`, overview);
    open("/b/b-1/purchases");
    expect(await screen.findByRole("link", { name: "Match with GSTR-2B" })).toHaveAttribute("href", "/b/b-1/gstr2b");
  });

  it("is the not-found page while the switch is off", async () => {
    server.reply(`${B}/gstr2b`, { status: 404, body: { error: { code: "not_found", message: "Not found" } } });
    open("/b/b-1/gstr2b");
    expect(await screen.findByRole("heading", { name: "We couldn't find that page" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Choose your GSTR-2B JSON file")).toBeNull();
  });

  it("shows the month's counts, what needs a look, the IMS action and the bills not in GSTR-2B", async () => {
    server.reply(`${B}/gstr2b`, overview);
    server.reply(`${B}/gstr2b/periods/2026-07`, { status: 200, body: report });
    open("/b/b-1/gstr2b");
    expect(await screen.findByRole("heading", { name: "Match with GSTR-2B" })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Jul 2026" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText(/An earlier upload for this month is replaced/)).toBeInTheDocument();
    const tiles = await screen.findByRole("list", { name: "Summary for Jul 2026" });
    expect(within(tiles).getByText("₹60.00")).toBeInTheDocument();
    expect(screen.getByText(/1 import record in this file is not matched yet/)).toBeInTheDocument();
    // #899: what Reject does, from the IMS rules, not "check with your CA"
    expect(screen.getByText(/a rejected record drops out of your recomputed GSTR-2B and gives no credit/)).toBeInTheDocument();
    expect(screen.queryByText(/your CA/)).toBeNull();
    // Need a look is the default: the matched record is not listed
    const table = screen.getByRole("region", { name: "Supplier records" });
    expect(within(table).queryByText("SUP-1")).toBeNull();
    const differs = within(table).getByText("SUP-2").closest("tr")!;
    expect(within(differs).getByText("Amounts differ")).toBeInTheDocument();
    expect(within(differs).getByText(/CGST ₹27.00 vs ₹30.00/)).toBeInTheDocument();
    expect(within(differs).getByText(IMS.accept_lower)).toBeInTheDocument();
    expect(within(differs).getByRole("link", { name: "₹60.00" })).toHaveAttribute("href", "/b/b-1/purchase-invoices/r-SUP-2");
    const rcm = within(table).getByText("SUP-3").closest("tr")!;
    expect(within(rcm).getByText("Reverse charge")).toBeInTheDocument();
    expect(within(rcm).getByText(IMS.no_ims_rcm)).toBeInTheDocument();
    const missing = screen.getByRole("region", { name: "Bills not in GSTR-2B" });
    expect(within(missing).getByRole("link", { name: "OLD-1" })).toHaveAttribute("href", "/b/b-1/purchase-invoices/r-OLD-1");
    fireEvent.click(screen.getByRole("button", { name: /Matched · 1/ }));
    expect(within(screen.getByRole("region", { name: "Supplier records" })).getByText("SUP-1")).toBeInTheDocument();
    expect(screen.queryByText("SUP-2")).toBeNull();
  });

  it("uploads a JSON file and shows why a file was refused", async () => {
    const refused = file({ id: "f-2", status: "rejected", period: null, reject_reason: "other_gstin", reject_message: "This GSTR-2B is for another GSTIN. Upload the file for this business's GSTIN." });
    server.reply(`${B}/gstr2b`, { status: 200, body: { periods: [], files: [refused] } });
    open("/b/b-1/gstr2b");
    expect(await screen.findByText(/This GSTR-2B is for another GSTIN/)).toBeInTheDocument();
    expect(screen.getByText(/No GSTR-2B uploaded yet/)).toBeInTheDocument();
    server.reply(`POST ${B}/gstr2b/files`, { status: 500 });
    fireEvent.change(screen.getByLabelText("Choose your GSTR-2B JSON file"), { target: { files: [new File(["{}"], "gstr2b.json", { type: "application/json" })] } });
    await screen.findByRole("alert").catch(() => undefined);
    const started = server.sent.find((s) => s.method === "POST" && s.path === `${B}/gstr2b/files`);
    expect(started?.body).toMatchObject({ file_name: "gstr2b.json", size_bytes: 2 });
    expect(started?.headers.get("Idempotency-Key")).toBeTruthy();
  });

  it("a billing user cannot open it", async () => {
    server = fakeApi();
    server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
    server.reply(ME, me("billing"), me("billing"));
    open("/b/b-1/gstr2b");
    expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
    expect(server.paths()).not.toContain(`${B}/gstr2b`);
  });

  it("names every result and IMS action", () => {
    expect(periodName("2026-12")).toBe("Dec 2026");
    expect(Object.keys(STATUS)).toHaveLength(6);
    expect(Object.values(IMS).every((t) => t.length > 0)).toBe(true);
  });
});
