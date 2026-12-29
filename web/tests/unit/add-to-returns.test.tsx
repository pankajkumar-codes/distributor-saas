import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { resetFormKeysForTests } from "../../src/kit/formKey";
import { fyOf } from "../../src/screens/uploads/AddToReturns";
import { fakeApi, type Reply } from "./fakeApi";

// #521: a read file goes into the returns from the Upload page (GET confirm-check, then POST confirm).
const RUN = "/api/v1/b/b-1/runs/r-1";
const CHECK = `${RUN}/confirm-check`;
const CONFIRM = `${RUN}/confirm`;
const ROWS = `${RUN}/rows`;
const RETURNS = "/api/v1/b/b-1/returns";
const me = (role: string) => ({ status: 200, body: { businesses: [{ business_id: "b-1", display_name: "Vaashi Essentials", gstin: null, role }] } });
const run = (over: Record<string, unknown> = {}) => ({ status: 200, body: { id: "r-1", status: "staged", months: ["2026-10"], counts: { new: 4 }, held_by_reason: {}, ...over } });
const check = (over: Record<string, unknown> = {}) => ({ status: 200, body: { run_id: "r-1", can_confirm: true, included: 4, changed: 0, left_out: { already_imported: 1 }, blockers: [], notes: [], ...over } });
const confirmed = { status: 200, body: { run_id: "r-1", documents: 4, lines: 4, accepted_changes: 0, skipped_changes: 0 } };
const gstr1 = { instance_id: "i-10", form: "GSTR1", period: "2026-10", period_label: "Oct 2026", period_start: "2026-10-01", period_end: "2026-10-31", due_date: "2026-11-11", due_date_confirmed: true, due_date_source_url: null, status: "open" };
const returns = (list: unknown[] = [gstr1]) => ({ status: 200, body: { fy: "2026-27", gstin: null, filing_frequency: "monthly", returns: list } });
const many = (r: Reply, n = 6) => Array.from({ length: n }, () => r);

let server: ReturnType<typeof fakeApi>;
function open({ role = "owner", runReply = run(), checks = [check()], listed = returns() }: { role?: string; runReply?: Reply; checks?: Reply[]; listed?: Reply } = {}) {
  resetSessionForTests();
  resetFormKeysForTests();
  server = fakeApi();
  server.reply("/api/v1/auth/refresh", { status: 200, body: { access_token: "t", expires_in: 3600 } });
  server.reply("/api/v1/me/businesses", me(role));
  server.reply("/api/v1/b/b-1/channels", { status: 200, body: { amazon: true, flipkart: false, meesho: false, own_invoices: false, answered: true } });
  const up = { id: "u-1", section: "amazon", file_name: "b2b-oct.csv", size_bytes: 9, status: "parsed", reject_reason: null, reject_message: null, run_id: "r-1", run_ids: ["r-1"], staged_run_ids: runReply.body && (runReply.body as { status: string }).status === "staged" ? ["r-1"] : [], raw_available: true, created_at: "2026-11-02T10:00:00Z" };
  server.reply("/api/v1/b/b-1/uploads", ...many({ status: 200, body: { uploads: [up] } }));
  server.reply(RUN, ...many(runReply));
  server.reply(CHECK, ...checks);
  server.reply(RETURNS, ...many(listed));
  window.history.replaceState(null, "", "/b/b-1/uploads/amazon");
  render(<App />);
}
afterEach(() => vi.unstubAllGlobals());
const posts = (path: string) => server.sent.filter((s) => s.path === path && s.method === "POST");

describe("adding a read file to the returns", () => {
  it("adds a clean file with one request and links to that month's GSTR-1", async () => {
    open();
    server.reply(RUN, run({ status: "confirmed" }));
    server.reply(CONFIRM, confirmed);
    expect(await screen.findByText("Ready to add to your returns")).toBeInTheDocument();
    expect(screen.getByText(/4 rows go into GSTR-1\. Not added: 1 already in an earlier file\./)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Add to my returns" }));
    expect(await screen.findByText("Added to your returns")).toBeInTheDocument();
    expect(screen.getByText("4 documents from this file are in your returns.")).toBeInTheDocument();
    expect(await within(await screen.findByRole("region", { name: "Your files" })).findByRole("link", { name: "Open GSTR-1 for Oct 2026" })).toHaveAttribute("href", "/b/b-1/filing/i-10");
    const [post] = posts(CONFIRM);
    expect(post.body).toEqual({ changed: [] });
    expect(post.headers.get("Idempotency-Key")).toBeTruthy();
    expect(server.sent.find((s) => s.path === RETURNS)?.url).toContain("fy=2026-27");
  });

  it("sends one request when Add is pressed twice quickly", async () => {
    open();
    server.reply(CONFIRM, confirmed);
    const add = await screen.findByRole("button", { name: "Add to my returns" });
    act(() => {
      add.click();
      add.click();
    });
    await screen.findByText("Added to your returns");
    expect(posts(CONFIRM)).toHaveLength(1);
  });

  it("asks to decide held rows first, with no Add button, and links to them", async () => {
    open({
      runReply: run({ counts: { new: 2, held: 2 } }),
      checks: [check({ can_confirm: false, included: 2, blockers: [{ code: "rows_undecided", label: "Decide the held rows first.", count: 2, rows: [3, 7], ca_items: [] }] })],
    });
    expect(await screen.findByText("Decide 2 held rows first")).toBeInTheDocument();
    expect(screen.getByText(/leave a held row out with a note/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add to my returns" })).toBeNull();
    expect(screen.getByRole("link", { name: "Review held rows" })).toHaveAttribute("href", "/b/b-1/uploads/runs/r-1/held");
  });

  it("shows other blockers in the server's words, with their row numbers", async () => {
    open({ checks: [check({ can_confirm: false, blockers: [{ code: "treatment_unconfirmed", label: "How this report enters GSTR-1 waits on your CA.", count: 4, rows: [], ca_items: ["1"] }, { code: "rows_invalid", label: "Some rows can't be read.", count: 25, rows: Array.from({ length: 20 }, (_, i) => i + 1), ca_items: [] }] })] });
    expect(await screen.findByText("This file can't go into your returns yet")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Your files" })).getByText("How this report enters GSTR-1 waits on your CA.")).toBeInTheDocument();
    expect(screen.getByText(/Some rows can't be read\. \(rows 1, 2, .*, 20, …\)/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add to my returns" })).toBeNull();
  });

  it("sends the chosen accept or skip for every row that changed since an earlier file", async () => {
    open({ checks: [check({ changed: 3 })] });
    server.reply(ROWS, { status: 200, body: { rows: [{ row_id: "w-1" }, { row_id: "w-2" }], has_more: true } }, { status: 200, body: { rows: [{ row_id: "w-3" }], has_more: false } });
    server.reply(CONFIRM, { status: 200, body: { run_id: "r-1", documents: 4, lines: 4, accepted_changes: 0, skipped_changes: 3 } });
    fireEvent.click(await screen.findByLabelText("Keep the earlier ones"));
    fireEvent.click(screen.getByRole("button", { name: "Add to my returns" }));
    await screen.findByText("Added to your returns");
    const lists = server.sent.filter((s) => s.path === ROWS);
    expect(lists.map((s) => new URL(s.url).searchParams.get("status"))).toEqual(["changed", "changed"]);
    expect(posts(CONFIRM)[0].body).toEqual({ changed: ["w-1", "w-2", "w-3"].map((row_id) => ({ row_id, choice: "skip" })) });
  });

  it("on a refusal shows the server's words and reads the check again; a retry reuses the key", async () => {
    open({ checks: [check(), check(), check()] });
    server.reply(CONFIRM, { status: 409, body: { error: { code: "confirm_blocked", message: "Something changed in this file. Look again." } } }, confirmed);
    fireEvent.click(await screen.findByRole("button", { name: "Add to my returns" }));
    expect(await screen.findByText("Something changed in this file. Look again.")).toBeInTheDocument();
    await waitFor(() => expect(server.sent.filter((s) => s.path === CHECK).length).toBeGreaterThan(1));
    fireEvent.click(screen.getByRole("button", { name: "Add to my returns" }));
    await screen.findByText("Added to your returns");
    const [first, second] = posts(CONFIRM);
    expect(second.headers.get("Idempotency-Key")).toBe(first.headers.get("Idempotency-Key"));
  });

  it("offers nothing to add when no row counts (#937)", async () => {
    open({ checks: [check({ included: 0, left_out: { skipped_zero: 2 } })] });
    expect(await screen.findByText(/No sales to add from this file\. Not added: 2 zero value\./)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /my returns$/ })).toBeNull();
  });

  it("says short HSN codes may only need last year's turnover band, and links to it (#937)", async () => {
    const note = { code: "hsn_band_missing", label: "Your turnover band for last year is not set." };
    open({ checks: [check({ can_confirm: false, blockers: [{ code: "hsn_too_short", label: "Some HSN codes are too short.", count: 1, rows: [2], ca_items: [] }], notes: [note] })] });
    expect(await screen.findByRole("link", { name: "Set last year's turnover band" })).toHaveAttribute("href", "/b/b-1/settings#last-year-band");
    expect(screen.getByText("Your turnover band for last year is not set.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Set it" })).toHaveAttribute("href", "/b/b-1/settings#last-year-band");
  });

  it("leaves the turnover note out when the file can go in without it (#937)", async () => {
    open({ checks: [check({ notes: [{ code: "hsn_band_missing", label: "Your turnover band for last year is not set." }] })] });
    await screen.findByText("Ready to add to your returns");
    expect(screen.queryByText("Your turnover band for last year is not set.")).toBeNull();
  });

  it("is not offered to a role that cannot upload, and asks the server nothing about it", async () => {
    open({ role: "ca" });
    await screen.findByText("b2b-oct.csv");
    await waitFor(() => expect(server.paths()).toContain(RUN));
    expect(screen.queryByRole("button", { name: "Add to my returns" })).toBeNull();
    expect(server.paths()).not.toContain(CHECK);
  });

  it("shows a file added earlier as added, linking to GST filing when no matching GSTR-1 is listed", async () => {
    open({ runReply: run({ status: "confirmed" }), listed: returns([]) });
    expect(await screen.findByText("Added to your returns")).toBeInTheDocument();
    expect(await within(await screen.findByRole("region", { name: "Your files" })).findByRole("link", { name: "Open GST filing" })).toHaveAttribute("href", "/b/b-1/filing");
    expect(server.paths()).not.toContain(CHECK);
  });
});

describe("fyOf", () => {
  it("puts April to March in one financial year", () => {
    expect(fyOf("2026-10")).toBe("2026-27");
    expect(fyOf("2027-03")).toBe("2026-27");
    expect(fyOf("2026-04")).toBe("2026-27");
    expect(fyOf("2099-12")).toBe("2099-00");
  });
});

describe("on the held-rows page", () => {
  it("offers Add to my returns once every held row is decided", async () => {
    resetSessionForTests();
    resetFormKeysForTests();
    server = fakeApi();
    server.reply("/api/v1/auth/refresh", { status: 200, body: { access_token: "t", expires_in: 3600 } });
    server.reply("/api/v1/me/businesses", me("owner"));
    server.reply("/api/v1/refdata/state-codes", { status: 200, body: { on: "2026-11-19", states: [] } });
    server.reply(RUN, ...many(run({ counts: { new: 3, held: 1 } })));
    const decidedRow = { row_id: "row-1", run_id: "r-1", file_name: "b2b-oct.csv", row_number: 1, status: "held", hold_reason: "bill_ship_diff", reason_label: "Bill-to and ship-to states differ", values: {}, errors: [], needs_ca_check: false, ca_check_note: null, allowed_actions: [], resolution: { action: "set_aside", note: "Wrong row", at: "2026-11-19T10:00:00Z", value: null } };
    server.reply(ROWS, ...many({ status: 200, body: { rows: [decidedRow], has_more: false } }));
    server.reply(CHECK, check({ included: 3, left_out: { set_aside: 1 } }));
    window.history.replaceState(null, "", "/b/b-1/uploads/runs/r-1/held");
    render(<App />);
    expect(await screen.findByRole("button", { name: "Add to my returns" })).toBeInTheDocument();
    expect(screen.getByText(/Not added: 1 left out by you\./)).toBeInTheDocument();
  });
});
