import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { fakeApi } from "./fakeApi";

const REFRESH = "/api/v1/auth/refresh";
const BIZ = "/api/v1/b/b-1/returns";
const INST = "11111111-1111-4111-8111-111111111111";
const DETAIL = `${BIZ}/${INST}`;
const B2B = `${DETAIL}/sections/b2b`;
const mine = (role = "owner") => ({
  status: 200,
  body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: "19ABCDE1234F1Z5", role }] },
});
const heads = (t = "0") => ({ taxable_value: t, igst: "0", cgst: "0", sgst: "0", cess: "0" });
const finding = (code: string, level: string, n: number, extra: Record<string, unknown> = {}) => ({
  code, level, message: `${code} message ${n}`, source_refs: [`a.xlsx row ${n}`], subject_fp: `${code}-${n}`, needs_ca_check: false, ...extra,
});
const detail = (over: Record<string, unknown> = {}) => ({
  status: 200,
  body: {
    instance: { instance_id: INST, form: "GSTR1", period: "2026-10", period_label: "October 2026", period_start: "2026-10-01", period_end: "2026-10-31", due_date: null, due_date_confirmed: false, due_date_source_url: null, status: "open" },
    draft: true, banner: "Draft: not filed. Check every figure against your own records before you use it.", fingerprint: "fp-1", line_items: 3, members_count: 2, report_only: true,
    totals: { liability: { ...heads("200.00"), cgst: "18.00", sgst: "18.00" }, table_12: heads("200.00"), gap: heads() },
    sections: [
      { name: "b2b", rows_count: 1, totals: heads("200.00") }, { name: "b2cl", rows_count: 0, totals: heads() }, { name: "b2cs", rows_count: 0, totals: heads() },
      { name: "cdnr", rows_count: 0, totals: heads() }, { name: "cdnur", rows_count: 0, totals: heads() }, { name: "hsn_b2b", rows_count: 0, totals: heads() }, { name: "hsn_b2c", rows_count: 0, totals: heads() },
    ],
    debit_notes: { count: 0, notice: null }, ca_flags: [], to_fill: { units: [], operator_gstins: [], unit_hint: null },
    findings: [finding("A-01", "warn", 2, { needs_ca_check: true }), finding("A-01", "warn", 3, { needs_ca_check: true }), finding("C-01", "block", 4)],
    finding_groups: [{ code: "A-01", level: "warn", count: 2, needs_ca_check: true }, { code: "C-01", level: "block", count: 1, needs_ca_check: false }],
    ...over,
  },
});
const page = (fingerprint = "fp-1", extra: Record<string, unknown> = {}) => ({
  status: 200,
  body: {
    section: "b2b", fingerprint, has_more: false, next_cursor: null,
    rows: [{ recipient_gstin: "27ABCDE1234F1Z5", recipient_name: "Acme", invoice_number: "INV-3", invoice_date: "2026-10-05", invoice_value: "236.00", pos_state_code: "19", rate: "18", taxable_value: "200.00", igst: "0", cgst: "18.00", sgst: "18.00", cess: "0", source_refs: ["a.xlsx row 2"] }],
    ...extra,
  },
});

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
});
afterEach(() => vi.unstubAllGlobals());

function open(role = "owner", tab?: string) {
  server.reply("/api/v1/me/businesses", mine(role));
  window.history.replaceState(null, "", `/b/b-1/filing/${INST}${tab ? `?tab=${tab}` : ""}`);
  render(<App />);
}

describe("A return (read-only)", () => {
  it("shows the draft note, totals, and checks with plain words, blocking first, A-01 as one group", async () => {
    server.reply(DETAIL, detail());
    open();
    expect(await screen.findByText(/Draft: not filed/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "GSTR-1, October 2026" })).toBeInTheDocument();
    const summaries = screen.getAllByText(/^(Fix this|Check and accept)$/).map((e) => e.textContent);
    expect(summaries[0]).toBe("Fix this"); // blocking group first
    expect(screen.getByText("HSN code missing")).toBeInTheDocument();
    const tax = screen.getByText("Tax does not equal taxable value times rate").closest("details")!;
    expect(within(tax).getByText("2 items")).toBeInTheDocument();
    expect(within(tax).queryByText(/CA check/)).not.toBeInTheDocument(); // no CA chips (#858)
    expect(within(tax).getByText(/A-01 message 2/)).toBeInTheDocument();
    // One check that blocks and one with two warnings: 2 things to fix, not 3 (#933).
    expect(screen.getByRole("tab", { name: /Fix the checks/ })).toHaveTextContent("2 things to fix");
    expect(screen.getByRole("tab", { name: /Fix the checks/ })).toHaveAttribute("aria-selected", "true"); // opens where the work is
    expect(screen.queryByRole("link", { name: /download/i })).toBeNull(); // nothing to download until a file is made
  });

  it("shows a check with warnings and information items as two groups, the warnings with their own Accept (#885)", async () => {
    server.reply(
      DETAIL,
      detail({
        findings: [finding("A-01", "warn", 2), finding("A-01", "warn", 3), finding("A-01", "info", 4)],
        finding_groups: [{ code: "A-01", level: "warn", count: 2, accepted: 0, needs_ca_check: false }, { code: "A-01", level: "info", count: 1, accepted: 0, needs_ca_check: false }],
      }),
    );
    open();
    await screen.findByText(/Draft: not filed/);
    const warn = screen.getByText("Tax does not equal taxable value times rate").closest("details")!;
    const info = screen.getByText(/1 tax amount is rounded to the paisa\. Nothing to do\./).closest("details")!; // not a check (#958)
    expect(within(warn).getByText("Check and accept")).toBeInTheDocument();
    expect(within(warn).getByText("2 items")).toBeInTheDocument();
    expect(within(warn).getByText(/A-01 message 2/)).toBeInTheDocument();
    expect(within(warn).queryByText(/A-01 message 4/)).toBeNull();
    expect(within(warn).getByRole("button", { name: "Accept as shown" })).toBeInTheDocument();
    expect(within(info).getByText(/A-01 message 4/)).toBeInTheDocument();
    expect(within(info).queryByRole("button", { name: "Accept as shown" })).toBeNull();
    expect(screen.getByRole("tab", { name: /Fix the checks/ })).toHaveTextContent("1 thing to fix");
  });

  it("shows a nil amount as a dash, never ₹0.00, and the totals match when the HSN summary agrees", async () => {
    server.reply(DETAIL, detail());
    open("owner", "file");
    await screen.findByText(/Draft: not filed/);
    const totals = screen.getByRole("region", { name: "Totals" });
    expect(within(totals).getByText("Matches")).toBeInTheDocument();
    expect(within(totals).getByText("₹200.00")).toBeInTheDocument();
    expect(within(totals).queryByText("₹0.00")).toBeNull();
    expect(within(totals).getAllByText("—").length).toBeGreaterThan(0);
  });

  it("loads a section's rows only when it is opened, with the source of each row", async () => {
    server.reply(DETAIL, detail());
    server.reply(B2B, page());
    open("owner", "contents");
    await screen.findByText(/Draft: not filed/);
    expect(server.paths()).not.toContain(B2B);
    fireEvent.click(screen.getByRole("button", { name: "See the rows of Sales to businesses (B2B)" }));
    const section = await screen.findByRole("region", { name: /Sales to businesses/ });
    expect(await within(section).findByText("INV-3")).toBeInTheDocument();
    expect(within(section).getByText("₹236.00")).toBeInTheDocument();
    expect(within(section).getByText("a.xlsx row 2")).toBeInTheDocument();
    expect(within(section).getByText("1–1 of 1 rows")).toBeInTheDocument();
    fireEvent.click(within(section).getByRole("button", { name: "All sections" }));
    expect(await screen.findByRole("region", { name: "What is in the return" })).toBeInTheDocument();
  });

  it("lists nil-rated sales (Table 8) and sales through e-commerce operators (Table 14), with their rows in plain words", async () => {
    const NIL = DETAIL + "/sections/nil";
    server.reply(DETAIL, detail({ sections: [{ name: "nil", rows_count: 1, totals: heads("500.00") }, { name: "eco", rows_count: 1, totals: heads("1000.00") }] }));
    server.reply(NIL, { status: 200, body: { section: "nil", has_more: false, next_cursor: null, fingerprint: "fp-1", rows: [{ supply_type: "INTRAB2C", ...heads("500.00"), source_refs: ["a.xlsx row 9"] }] } });
    open("owner", "contents");
    await screen.findByText(/Draft: not filed/);
    expect(screen.getByText("Sales through e-commerce operators")).toBeInTheDocument();
    expect(screen.getByText("Table 14")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "See the rows of Nil-rated sales (0%) (NIL)" }));
    const section = await screen.findByRole("region", { name: /Nil-rated sales/ });
    expect(await within(section).findByText("Intra-state, to unregistered buyers")).toBeInTheDocument();
    expect(within(section).getByText("₹500.00")).toBeInTheDocument();
  });

  it("stops and asks for a reload when a page comes from a different build", async () => {
    server.reply(DETAIL, detail());
    server.reply(B2B, page("fp-2"));
    open("owner", "contents");
    await screen.findByText(/Draft: not filed/);
    fireEvent.click(screen.getByRole("button", { name: "See the rows of Sales to businesses (B2B)" }));
    expect(await screen.findByText(/This return changed while you were reading it/)).toBeInTheDocument();
    expect(screen.queryByText("INV-3")).toBeNull();
  });

  it("asks the server for the next lot only when a page needs it, and stops when that lot comes from a different build", async () => {
    const many = (fp: string, from: number, n: number, more: boolean) =>
      page(fp, { has_more: more, next_cursor: more ? "100" : null, rows: Array.from({ length: n }, (_, i) => ({ ...page().body.rows[0], invoice_number: `INV-${from + i}` })) });
    server.reply(DETAIL, detail({ sections: [{ name: "b2b", rows_count: 12, totals: heads("200.00") }] }));
    server.reply(B2B, many("fp-1", 1, 8, true), many("fp-2", 9, 4, false));
    open("owner", "contents");
    await screen.findByText(/Draft: not filed/);
    fireEvent.click(screen.getByRole("button", { name: "See the rows of Sales to businesses (B2B)" }));
    expect(await screen.findByText("INV-8")).toBeInTheDocument();
    expect(screen.getByText("1–8 of 12 rows")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByText(/This return changed while you were reading it/)).toBeInTheDocument();
    expect(screen.queryByText("INV-3")).toBeNull();
  });

  it("shows the debit-note notice", async () => {
    server.reply(DETAIL, detail({ debit_notes: { count: 2, notice: "2 debit note(s) are not in this return yet. They need a CA check." } }));
    open();
    expect(await screen.findByText(/2 debit note\(s\) are not in this return yet/)).toBeInTheDocument();
  });

  it("is a not-found page for a 404, such as a billing user or another business's id", async () => {
    server.reply(DETAIL, { status: 404, body: { error: { code: "not_found", message: "Not found." } } });
    open("billing");
    expect(await screen.findByText("You don't have access to this page")).toBeInTheDocument();
  });

  it("links to the return from the filing home for an owner, and billing cannot see the filing page", async () => {
    const row = { instance_id: INST, form: "GSTR1", period: "2026-10", period_label: "October 2026", period_start: "2026-10-01", period_end: "2026-10-31", due_date: null, due_date_confirmed: false, due_date_source_url: null, status: "open" };
    const list = { status: 200, body: { fy: "2026-27", filing_frequency: "monthly", returns: [row] } };
    for (const [role, linked] of [["owner", true], ["billing", false]] as const) {
      resetSessionForTests();
      server = fakeApi();
      server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
      server.reply("/api/v1/me/businesses", mine(role));
      server.reply(BIZ, list, list);
      window.history.replaceState(null, "", "/b/b-1/filing");
      const view = render(<App />);
      if (linked) {
        await screen.findByText("October 2026");
        expect(screen.queryAllByRole("link", { name: "Open GSTR-1 for October 2026" }).length).toBeGreaterThan(0); // the fixture answers both years with one row
      } else {
        await screen.findByText(/You don't have access to this page/); // returns.view: billing is turned away, and nothing was fetched
        expect(server.sent.some((s) => s.path.endsWith("/returns"))).toBe(false);
      }
      view.unmount();
    }
  });
});

describe("A quarter with an IFF month that can still be filed (#507)", () => {
  const msg = "Will be included in this quarterly return unless you file the IFF for Nov 2026 by 13-Dec-2026.";
  const provisional = [{ period_label: "Nov 2026", iff_due_date: "2026-12-13", documents: ["INV-3"], message: msg }];

  it("says so above the sections and beside each of its rows", async () => {
    server.reply(DETAIL, detail({ provisional }));
    server.reply(B2B, page("fp-1", { provisional }));
    open("owner", "contents");
    expect(await screen.findByText(`${msg} That covers 1 document: INV-3.`)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /See the rows of Sales to businesses/ }));
    const row = (await screen.findByText("INV-3")).closest("tr")!;
    expect(within(row).getByText(msg)).toBeInTheDocument();
  });

  it("shows nothing of the kind when there is none", async () => {
    server.reply(DETAIL, detail());
    server.reply(B2B, page());
    open("owner", "contents");
    fireEvent.click(await screen.findByRole("button", { name: /See the rows of Sales to businesses/ }));
    await screen.findByText("INV-3");
    expect(screen.queryByText(/unless you file the IFF/)).toBeNull();
  });
});

describe("One row of steps (#933)", () => {
  const T13 = `${DETAIL}/table13`;
  const t13 = (confirmed: boolean) => ({ status: 200, body: { applies: true, required: true, confirmed, stale: false, version: confirmed ? 1 : null, fingerprint: "t", rows: [], warnings: [], checks: [], number_total: 0 } });
  const names = () => screen.getAllByRole("tab").map((t) => t.querySelector("b")!.textContent);
  const selected = () => screen.getAllByRole("tab").filter((t) => t.getAttribute("aria-selected") === "true").map((t) => t.querySelector("b")!.textContent);

  it("has no second row, highlights only the step on screen, and leaves Documents issued out of the things to fix", async () => {
    server.reply(DETAIL, detail({ findings: [finding("C-08", "block", 1), finding("C-01", "block", 2)], finding_groups: [{ code: "C-08", level: "block", count: 1, needs_ca_check: false }, { code: "C-01", level: "block", count: 1, needs_ca_check: false }] }));
    server.reply(T13, t13(false));
    open();
    await screen.findByText(/Draft: not filed/);
    expect(screen.getAllByRole("tablist")).toHaveLength(1);
    expect(screen.queryByRole("list", { name: "Steps for this return" })).toBeNull();
    expect(names()).toEqual(["Your sales", "Fix the checks", "Documents issued", "Make the file", "Mark as filed"]);
    expect(selected()).toEqual(["Fix the checks"]);
    expect(screen.getByRole("tab", { name: /Fix the checks/ })).toHaveTextContent("1 thing to fix");
    expect(screen.queryByText(/Table 13\) not confirmed/)).toBeNull(); // it is the next step, not a check to fix here
    expect(screen.getByText("Fix 1 thing, confirm documents issued, then make the file.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: /Your sales/ }));
    expect(selected()).toEqual(["Your sales"]);
    fireEvent.click(screen.getByRole("button", { name: "Next: Fix the checks" }));
    expect(selected()).toEqual(["Fix the checks"]);
    expect(screen.queryByRole("button", { name: /^Next: Documents/ })).toBeNull(); // not until this step is done
  });

  it("shows every check to fix at once and folds away the ones that need nothing", async () => {
    const codes = ["C-01", "C-02", "C-03", "C-05", "C-10"];
    server.reply(DETAIL, detail({ findings: [...codes.map((c, i) => finding(c, "block", i)), finding("A-04", "info", 9)], finding_groups: [...codes.map((code) => ({ code, level: "block", count: 1, needs_ca_check: false })), { code: "A-04", level: "info", count: 1, needs_ca_check: false }] }));
    open();
    await screen.findByText(/Draft: not filed/);
    const panel = screen.getByRole("region", { name: "Fix the checks" });
    expect(within(panel).getAllByText("Fix this")).toHaveLength(5);
    expect(within(panel).queryByRole("button", { name: "Next" })).toBeNull(); // no pages
    expect(within(panel).getByText("HSN code missing").closest("details")).toHaveAttribute("open"); // the first is open
    expect(within(panel).getByText("Invoice number also used in another financial year").closest("details.rest")).not.toHaveAttribute("open");
  });

  it("lists what is not built on the step that makes the file, and a note apart from it", async () => {
    server.reply(DETAIL, detail({ findings: [], finding_groups: [], ca_flags: [{ code: "exports_sez_rcm", text: "Exports go in Table 6A.", kind: "portal" }, { code: "marketplace_reports", text: "Cash back is counted.", kind: "note" }] }));
    open("owner", "file");
    const box = await screen.findByRole("region", { name: "Not in this file" });
    expect(within(box).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Exports go in Table 6A."]);
    expect(within(box).getByText("Cash back is counted.")).toHaveClass("hint");
    expect(screen.queryByText(/does not build yet/)).toBeNull();
  });

  it("ticks Make the file and opens on Mark as filed when a file was made on an earlier visit", async () => {
    server.reply(DETAIL, detail({ findings: [], finding_groups: [], export: { ready: true, reasons: [], to_accept: 0 } }));
    server.reply(T13, t13(true));
    server.reply(`${DETAIL}/changes`, { status: 200, body: { reference: { purpose: "export", version: 1 }, same: true, difference: { added: [], removed: [], changed: [], summaries: [] } } });
    open();
    await screen.findByText(/Draft: not filed/);
    expect(selected()).toEqual(["Mark as filed"]);
    expect(screen.getByRole("tab", { name: /Make the file/ })).toHaveTextContent("File made");
  });
});

describe("Filling in a check where it is shown (#934)", () => {
  const SETTINGS = "/api/v1/b/b-1/marketplace-settings";
  const units = { status: 200, body: [{ code: "NOS", name: "Numbers" }, { code: "PCS", name: "Pieces" }] };
  const block = (code: string, n: number) => ({ findings: Array.from({ length: n }, (_, i) => finding(code, "block", i)), finding_groups: [{ code, level: "block", count: n, needs_ca_check: false }] });
  const clear = detail({ findings: [], finding_groups: [] });

  it("saves one unit for every marketplace that has none, and the check goes", async () => {
    server.reply("/api/v1/b/b-1/units", units);
    server.reply(DETAIL, detail({ ...block("C-18", 16), to_fill: { units: ["flipkart", "meesho"], operator_gstins: [], unit_hint: null } }), clear);
    for (const m of ["flipkart", "meesho"]) server.reply(`${SETTINGS}/default-unit/${m}`, { status: 200, body: { marketplace: m, value: "PCS" } });
    open();
    expect(await screen.findByText(/The sales files from Flipkart and Meesho don't say/)).toBeInTheDocument();
    const save = screen.getByRole("button", { name: "Use for all these sales" });
    expect(save).toBeDisabled(); // nothing is chosen for the seller
    expect(screen.getByText("See the 16 items")).toBeInTheDocument();
    await screen.findByRole("option", { name: "Pieces (PCS)" });
    fireEvent.change(screen.getByLabelText("How are these goods counted?"), { target: { value: "PCS" } });
    fireEvent.click(save);
    expect(await screen.findByText("The checks found nothing to look at.")).toBeInTheDocument();
    expect(server.sent.filter((s) => s.path.includes("default-unit")).map((s) => [s.path.split("/").pop(), s.body])).toEqual([["flipkart", { value: "PCS" }], ["meesho", { value: "PCS" }]]);
  });

  it("offers the unit of the seller's other sales and saves it only on the button", async () => {
    server.reply("/api/v1/b/b-1/units", units);
    server.reply(DETAIL, detail({ ...block("C-18", 1), to_fill: { units: ["meesho"], operator_gstins: [], unit_hint: "PCS" } }));
    open();
    await screen.findByRole("option", { name: "Pieces (PCS)" });
    expect(screen.getByLabelText("How are these goods counted?")).toHaveValue("PCS");
    expect(screen.getByText(/Your other sales use PCS/)).toBeInTheDocument();
    expect(server.sent.some((s) => s.path.includes("default-unit"))).toBe(false);
  });

  it("asks for the GSTIN of the marketplace that is missing, with the server's own refusal under the box", async () => {
    server.reply(DETAIL, detail({ ...block("C-21", 4), to_fill: { units: [], operator_gstins: ["amazon"], unit_hint: null } }));
    server.reply(`${SETTINGS}/amazon-gstin`, { status: 422, body: { error: { code: "gstin_checksum", message: "Check this GSTIN.", field: "value" } } });
    open();
    const box = await screen.findByLabelText("Amazon's GSTIN for your state");
    expect(screen.queryByLabelText("Flipkart's GSTIN for your state")).toBeNull();
    fireEvent.change(box, { target: { value: "19ccccc0000c1c5" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Amazon's GSTIN" }));
    await waitFor(() => expect(box).toHaveAttribute("aria-invalid", "true"));
    expect(server.sent.find((s) => s.path === `${SETTINGS}/amazon-gstin`)!.body).toEqual({ value: "19CCCCC0000C1C5" });
  });

  it("keeps a warning about the GSTIN on screen until the seller says it is right", async () => {
    server.reply(DETAIL, detail({ ...block("C-21", 1), to_fill: { units: [], operator_gstins: ["flipkart"], unit_hint: null } }), clear);
    server.reply(`${SETTINGS}/flipkart-gstin`, { status: 200, body: { marketplace: "flipkart", value: "19ABCDE1234F1Z5", warnings: ["This is your own GSTIN."] } });
    open();
    fireEvent.change(await screen.findByLabelText("Flipkart's GSTIN for your state"), { target: { value: "19ABCDE1234F1Z5" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Flipkart's GSTIN" }));
    expect(await screen.findByText("This is your own GSTIN.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "It is right, keep it" }));
    expect(await screen.findByText("The checks found nothing to look at.")).toBeInTheDocument();
  });

  it("tells a CA who can fill it in, and shows no form", async () => {
    server.reply(DETAIL, detail({ ...block("C-18", 2), to_fill: { units: ["flipkart"], operator_gstins: [], unit_hint: null } }));
    open("ca");
    expect(await screen.findByText(/The owner or an admin can fill this in/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Use for all these sales" })).toBeNull();
  });

  it("keeps all rounding in one closed line, and offers a reason to pick for a real difference", async () => {
    server.reply(DETAIL, detail({
      findings: [finding("A-01", "warn", 1), finding("A-01", "info", 2), finding("C-17", "info", 3)],
      finding_groups: [
        { code: "A-01", level: "warn", count: 1, accepted: 0, needs_ca_check: false },
        { code: "A-01", level: "info", count: 1, accepted: 0, needs_ca_check: false },
        { code: "C-17", level: "info", count: 1, accepted: 0, needs_ca_check: false },
      ],
    }));
    open();
    expect(await screen.findByText("Tax does not equal taxable value times rate")).toBeInTheDocument();
    const note = screen.getByText(/2 tax amounts are rounded to the paisa\. Nothing to do\./).closest("details")!; // both checks, one line (#958)
    expect(note).not.toHaveAttribute("open");
    expect(within(note).getByText("A-01 message 2")).toBeInTheDocument();
    expect(within(note).getByText("C-17 message 3")).toBeInTheDocument();
    expect(within(note).queryByText("A-01")).toBeNull(); // no codes or counts to go through
    expect(screen.queryByText(/more checks? that needs? nothing/)).toBeNull();
    const reason = screen.getByLabelText("Why is this fine to file as it is?"); // only the real one asks
    expect(reason).toHaveValue(""); // nothing is chosen for the seller
    expect(screen.getByRole("button", { name: "Accept as shown" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Use “This is the tax printed on the invoice.”" }));
    expect(reason).toHaveValue("This is the tax printed on the invoice.");
    expect(screen.getByRole("button", { name: "Accept as shown" })).toBeEnabled();
  });

  it("offers no ready reason that a report doesn't exist when it is uploaded and waiting", async () => {
    const waiting = { ...finding("C-24", "warn", 1), message: "Flipkart's Cash Back sheet for November 2026 is uploaded but not added to your returns." };
    server.reply(DETAIL, detail({ findings: [waiting], finding_groups: [{ code: "C-24", level: "warn", count: 1, accepted: 0, needs_ca_check: false }] }));
    open();
    expect(await screen.findByLabelText("Why is this fine to file as it is?")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /There was no such report/ })).toBeNull();
  });
});
