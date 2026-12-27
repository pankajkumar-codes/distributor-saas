import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { daysUntil, outcomeText } from "../../src/screens/annual/AnnualReturnsPage";
import { limitText } from "../../src/screens/annual/AnnualYearPage";
import { fakeApi } from "./fakeApi";

vi.mock("../../src/features", () => ({ FEATURES: { invoicing: true } }));

// Annual return (#706): made-up GSTIN and figures only.
const REFRESH = "/api/v1/auth/refresh";
const ME = "/api/v1/me/businesses";
const B = "/api/v1/b/b-1";
const me = (role = "owner", annual_return = true) => ({
  status: 200,
  body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: "19AAAAA0000A1Z5", role }], features: { annual_return } },
});
const notFound = { status: 404, body: { error: { code: "not_found", message: "Not found" } } };
const summary = (over: Record<string, unknown> = {}) => ({
  fy: "2026-27", year_start: "2026-04-01", year_end: "2027-03-31", year_over: true, due_date: "2027-12-31", due_date_confirmed: true,
  due_date_source_url: null, returns_filed: 4, returns_expected: 24, outcome: null, ...over,
});
const line = (code: string, label: string, source: string, returns: number, taxable: string | null, igst = "0", cgst = "0") => ({
  code, label, source, returns, taxable_value: taxable, igst, cgst, sgst: cgst, cess: "0",
});
const detail = (over: Record<string, unknown> = {}) => ({
  ...summary(), gstin: "19AAAAA0000A1Z5", exempt_limit: "20000000", exempt_limit_confirmed: false, exempt_limit_source_url: "https://example.org/n",
  turnover_band: null,
  months: [
    { month: "2026-04-01", label: "Apr 2026", gstr1: "not_in_kartaa", gstr3b: "not_in_kartaa", iff_filed: false },
    { month: "2026-10-01", label: "Oct 2026", gstr1: "filed", gstr3b: "filed", iff_filed: false },
    { month: "2026-11-01", label: "Nov 2026", gstr1: "filed", gstr3b: "not_filed", iff_filed: false },
  ],
  not_counted: ["Apr 2026 is not in Kartaa", "Nov 2026 GSTR-3B is not marked filed"],
  worksheet: {
    mapping_status: "provisional", builder_version: "ar-2",
    lines: [
      line("4A", "Sales to consumers (B2C), after their credit and debit notes", "GSTR1", 2, "400.00", "20.00"),
      line("4B", "Sales to registered buyers (B2B)", "GSTR1", 2, "123456.50", "0", "180.00"),
      line("6A", "Input tax credit taken in GSTR-3B (total; the portal shows it as 6A1 and 6A2)", "GSTR3B", 1, null, "50.00"),
      line("4J", "Debit notes to registered buyers", "GSTR1", 0, "0"),
    ],
    hsn: [{ hsn: "3401", uqc: "PCS", rate: "18", quantity: "18.000", taxable_value: "1800.00", igst: "0", cgst: "162.00", sgst: "162.00", cess: "0" }],
    held_taxable_value: "2200.00", gstr1_counted: 2, gstr3b_counted: 1, gstr3b_without_worksheet: ["Dec 2026"],
    not_built: [{ tables: "5", reason: "Exempt, nil-rated and non-GST supplies." }],
  },
  history: [], files: null, ...over,
});
const ok = (body: unknown) => ({ status: 200, body });

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
});
afterEach(() => vi.unstubAllGlobals());

const open = (path: string, role = "owner", on = true) => {
  server.reply(ME, me(role, on), me(role, on));
  window.history.replaceState(null, "", path);
  render(<App />);
};

describe("Annual return (GSTR-9)", () => {
  it("words a limit in crores and counts the days to the due date", () => {
    expect(limitText("20000000")).toBe("Rs 2 crore");
    expect(limitText("20000000.00")).toBe("Rs 2 crore");
    expect(limitText("1500000")).toBe("₹15,00,000.00");
    expect(daysUntil("2026-12-31", "2026-12-14")).toBe(17);
    expect(daysUntil("2026-12-31", "2027-01-02")).toBe(-2);
    expect(outcomeText({ outcome: null, year_over: false }).label).toBe("Year not over");
    expect(outcomeText({ outcome: null, year_over: true }).label).toBe("Nothing recorded");
  });

  it("is the not-found page while the switch is off (the server's 404)", async () => {
    server.reply(`${B}/annual-returns`, notFound);
    open("/b/b-1/annual-returns", "owner", false);
    expect(await screen.findByText("We couldn't find that page")).toBeInTheDocument();
    expect(screen.queryByText("Annual return (GSTR-9)", { selector: "h1" })).toBeNull();
  });

  it("lists the years with due dates, filed counts and what is recorded", async () => {
    server.reply(`${B}/annual-returns`, ok({
      gstin: "19AAAAA0000A1Z5",
      years: [
        summary({ fy: "2027-28", year_over: false, due_date: "2028-12-31", returns_filed: 1, returns_expected: 2 }),
        summary({ outcome: { kind: "filed", filed_on: "2027-11-12", arn: "AA1911270012345", recorded_at: "2027-11-12T06:00:00Z", returns_not_counted: 0 } }),
      ],
    }));
    open("/b/b-1/annual-returns");
    expect(await screen.findByText("Annual return (GSTR-9)", { selector: "h1" })).toBeInTheDocument();
    const rows = screen.getAllByRole("row");
    expect(within(rows[1]).getByText("Year not over")).toBeInTheDocument();
    expect(within(rows[1]).getByText("1 of 2 so far")).toBeInTheDocument();
    expect(within(rows[2]).getByText("Filed")).toBeInTheDocument();
    expect(within(rows[2]).getByText("4 of 24")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the annual return for 2026-27" })).toHaveAttribute("href", "/b/b-1/annual-returns/2026-27");
    expect(screen.getByText(/GSTR-9A \(composition\) and GSTR-9C are not supported/)).toBeInTheDocument();
  });

  it("drops the not-checked chip once the limit is read from the notification (#719)", async () => {
    server.reply(`${B}/annual-returns/2026-27`, ok({ ...detail(), exempt_limit_confirmed: true }));
    open("/b/b-1/annual-returns/2026-27");
    expect(await screen.findByText("Annual return for 2026-27", { selector: "h1" })).toBeInTheDocument();
    expect(screen.getByText(/need not file GSTR-9/)).toBeInTheDocument();
    expect(screen.queryByText("We have not checked this against the notification")).not.toBeInTheDocument();
  });

  it("shows the question as unchecked, the months, what is left out, and the worksheet", async () => {
    server.reply(`${B}/annual-returns/2026-27`, ok(detail()));
    open("/b/b-1/annual-returns/2026-27");
    expect(await screen.findByText("Annual return for 2026-27", { selector: "h1" })).toBeInTheDocument();
    expect(screen.getByText("We have not checked this against the notification")).toBeInTheDocument();
    expect(screen.getByText("Check each figure against the portal's auto-filled value")).toBeInTheDocument();
    expect(screen.getByLabelText("My total turnover was up to Rs 2 crore.")).not.toBeChecked();
    expect(screen.getByText("₹2,200.00")).toBeInTheDocument();
    const months = screen.getByRole("region", { name: "The year's months" });
    expect(within(months).getAllByText("Not in Kartaa")).toHaveLength(2);
    expect(within(months).getByText("Not filed")).toBeInTheDocument();
    expect(screen.getByText("Nov 2026 GSTR-3B is not marked filed")).toBeInTheDocument();
    expect(screen.getByText("Dec 2026 GSTR-3B was marked filed with no worksheet in Kartaa")).toBeInTheDocument();
    const tables = screen.getByRole("region", { name: "GSTR-9 tables" });
    expect(within(tables).getByText("₹1,23,456.50")).toBeInTheDocument(); // shown from the string, Indian grouping
    expect(within(tables).getByText("GSTR-3B, 1 filed")).toBeInTheDocument();
    expect(within(tables).getByText("None")).toBeInTheDocument();
    expect(screen.getByText("3401")).toBeInTheDocument();
    expect(screen.getByText(/Exempt, nil-rated and non-GST supplies/)).toBeInTheDocument();
    // "Not required" is offered only after the turnover answer
    expect(screen.queryByRole("button", { name: "Record “Not required”" })).toBeNull();
    expect(screen.getByText(/First answer in step 1/)).toBeInTheDocument();
  });

  it("saves the turnover answer, then records Not required", async () => {
    server.reply(`${B}/annual-returns/2026-27`, ok(detail()));
    server.reply(`POST ${B}/annual-returns/2026-27/turnover`, ok(detail({ turnover_band: "up_to_limit" })));
    server.reply(`POST ${B}/annual-returns/2026-27/not-required`, ok(detail({
      turnover_band: "up_to_limit",
      outcome: { kind: "not_required", filed_on: null, arn: null, recorded_at: "2027-05-03T06:00:00Z", returns_not_counted: 20 },
    })));
    open("/b/b-1/annual-returns/2026-27");
    const save = await screen.findByRole("button", { name: "Save my answer" });
    expect(save).toBeDisabled();
    fireEvent.click(screen.getByLabelText("I am not sure."));
    expect(save).toBeDisabled(); // nothing is recorded for "not sure"
    fireEvent.click(screen.getByLabelText("My total turnover was up to Rs 2 crore."));
    fireEvent.click(save);
    fireEvent.click(await screen.findByRole("button", { name: "Record “Not required”" }));
    expect(await screen.findByText("Not required", { selector: "strong" })).toBeInTheDocument();
    expect(server.sent.find((s) => s.path.endsWith("/turnover"))?.body).toEqual({ band: "up_to_limit" });
    expect(screen.queryByRole("button", { name: "Mark as filed" })).toBeNull();
  });

  it("marks the year filed with the date and ARN, and the owner can reopen with a reason", async () => {
    const filed = { kind: "filed", filed_on: "2026-12-01", arn: "AA1911270012345", recorded_at: "2026-12-01T06:00:00Z", returns_not_counted: 2 };
    server.reply(`${B}/annual-returns/2026-27`, ok(detail()));
    server.reply(`POST ${B}/annual-returns/2026-27/filed`, ok(detail({ outcome: filed })));
    server.reply(`POST ${B}/annual-returns/2026-27/reopen`, ok(detail()));
    open("/b/b-1/annual-returns/2026-27");
    const mark = await screen.findByRole("button", { name: "Mark as filed" });
    expect(mark).toBeDisabled();
    expect(screen.getByText(/2 items of this year are not marked filed in Kartaa/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Date you filed"), { target: { value: "2026-12-01" } });
    fireEvent.change(screen.getByLabelText("ARN the portal gave you"), { target: { value: "AA1911270012345" } });
    fireEvent.click(mark);
    expect(await screen.findByText("AA1911270012345")).toBeInTheDocument();
    expect(server.sent.find((s) => s.path.endsWith("/filed"))?.body).toEqual({ filed_on: "2026-12-01", arn: "AA1911270012345" });
    fireEvent.click(screen.getByRole("button", { name: "Reopen" }));
    const go = screen.getByRole("button", { name: "Reopen this year" });
    expect(go).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Why are you reopening this year?"), { target: { value: "Wrong ARN" } });
    fireEvent.click(go);
    expect(await screen.findByRole("button", { name: "Mark as filed" })).toBeInTheDocument();
    expect(server.sent.find((s) => s.path.endsWith("/reopen"))?.body).toEqual({ reason: "Wrong ARN" });
  });

  it("gives a CA no Reopen, and a year that is not over no forms", async () => {
    const filed = { kind: "filed", filed_on: "2027-11-12", arn: "AA1", recorded_at: "2027-11-12T06:00:00Z", returns_not_counted: 0 };
    server.reply(`${B}/annual-returns/2026-27`, ok(detail({ outcome: filed })));
    open("/b/b-1/annual-returns/2026-27", "ca");
    expect(await screen.findByText("AA1")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reopen" })).toBeNull();
  });

  it("offers no answer or outcome before the year is over", async () => {
    server.reply(`${B}/annual-returns/2027-28`, ok(detail({ fy: "2027-28", year_over: false, year_end: "2028-03-31" })));
    open("/b/b-1/annual-returns/2027-28");
    expect(await screen.findByText("Annual return for 2027-28", { selector: "h1" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save my answer" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Mark as filed" })).toBeNull();
    expect(screen.getAllByText(/once the year is over/).length).toBe(2);
  });

  it("shows nothing about files while the server sends none", async () => {
    server.reply(`${B}/annual-returns/2026-27`, ok(detail()));
    open("/b/b-1/annual-returns/2026-27");
    await screen.findByRole("heading", { name: "4. Record what you did" });
    expect(screen.queryByRole("heading", { name: /Files you uploaded/ })).toBeNull();
  });

  it("says when the year's files go, and keeps them when asked", async () => {
    const files = { count: 12, keep: false, delete_on: "2028-01-30", deleted: 0, deleted_on: null };
    server.reply(`${B}/annual-returns/2026-27`, ok(detail({ files })));
    server.reply(`POST ${B}/annual-returns/2026-27/keep-files`, ok(detail({ files: { ...files, keep: true, delete_on: null } })));
    open("/b/b-1/annual-returns/2026-27");
    await screen.findByRole("heading", { name: "Files you uploaded in 2026-27" });
    expect(screen.getByText("Kartaa will delete 12 files on 30-Jan-2028.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Keep my files" }));
    expect(await screen.findByText("Kartaa is keeping 12 files for this year, as you asked.")).toBeInTheDocument();
    expect(server.sent.find((x) => x.path.endsWith("/keep-files"))?.body).toEqual({ keep: true });
    expect(screen.getByRole("button", { name: "Allow Kartaa to delete them" })).toBeInTheDocument();
  });

  it("says files wait for the annual return and shows what was deleted", async () => {
    server.reply(`${B}/annual-returns/2026-27`, ok(detail({ files: { count: 1, keep: false, delete_on: null, deleted: 3, deleted_on: "2028-01-30" } })));
    open("/b/b-1/annual-returns/2026-27");
    expect(await screen.findByText(/Kartaa stores 1 file for this year\. They are deleted only after you record/)).toBeInTheDocument();
    expect(screen.getByText(/Kartaa deleted 3 files of this year on 30-Jan-2028/)).toBeInTheDocument();
  });

  it("is the no-access page for the billing role", async () => {
    open("/b/b-1/annual-returns/2026-27", "billing");
    expect(await screen.findByText("You don't have access to this page")).toBeInTheDocument();
    expect(server.paths()).not.toContain(`${B}/annual-returns/2026-27`);
  });
});
