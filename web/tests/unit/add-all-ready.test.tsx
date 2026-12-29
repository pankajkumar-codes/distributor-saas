import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { fakeApi } from "./fakeApi";

// What to do next, across every card of Upload your reports (#853, #893, #935, #937).
const B = "/api/v1/b/b-1";
type Over = Record<string, unknown>;
const file = (id: string, over: Over = {}) => ({ id: `u-${id}`, section: "amazon", file_name: `${id}.csv`, size_bytes: 9, status: "parsed", reject_reason: null, reject_message: null, run_id: `r-${id}`, run_ids: [`r-${id}`], staged_run_ids: [`r-${id}`], raw_available: true, warnings: [], repeat_of: null, read_again: false, created_at: "2026-11-02T10:00:00Z", ...over });
const run = (id: string, status = "staged") => ({ status: 200, body: { id: `r-${id}`, status, months: ["2026-10"], counts: { new: 4 }, held_by_reason: {} } });
const check = (over: Over = {}) => ({ status: 200, body: { can_confirm: true, included: 4, changed: 0, left_out: {}, blockers: [], notes: [], ...over } });
const blocked = (code: string, label: string, notes: unknown[] = []) => check({ can_confirm: false, blockers: [{ code, label, count: 1, rows: [2], ca_items: [] }], notes });

let server: ReturnType<typeof fakeApi>;
function open(files: ReturnType<typeof file>[], checks: Record<string, ReturnType<typeof check>> = {}, role = "owner", path = "/b/b-1/uploads") {
  resetSessionForTests();
  server = fakeApi();
  server.reply("/api/v1/auth/refresh", { status: 200, body: { access_token: "t", expires_in: 3600 } });
  server.reply("/api/v1/me/businesses", { status: 200, body: { businesses: [{ business_id: "b-1", display_name: "Vaashi Essentials", gstin: null, role }] } });
  server.reply(`${B}/channels`, { status: 200, body: { amazon: true, flipkart: false, meesho: false, own_invoices: false, answered: true } });
  server.reply(`${B}/uploads`, ...Array.from({ length: 9 }, () => ({ status: 200, body: { uploads: files } })));
  server.reply(`${B}/returns`, ...Array.from({ length: 9 }, () => ({ status: 200, body: { fy: "2026-27", gstin: null, filing_frequency: "monthly", returns: [] } })));
  for (const f of files) {
    const id = f.id.slice(2);
    for (let i = 0; i < 9; i++) {
      server.reply(`${B}/runs/r-${id}`, run(id, (f.staged_run_ids as string[]).length ? "staged" : "confirmed"));
      server.reply(`${B}/runs/r-${id}/confirm-check`, checks[id] ?? check());
    }
  }
  window.history.replaceState(null, "", path);
  render(<App />);
}
afterEach(() => vi.unstubAllGlobals());
const next = async () => within(await screen.findByRole("region", { name: "What to do next" }));
const posts = (path: string) => server.sent.filter((s) => s.path === path && s.method === "POST");

describe("Upload your reports: what to do next", () => {
  it("shows the three steps, and no list, before any file is there", async () => {
    open([]);
    expect(await screen.findByRole("list", { name: "How it works" })).toHaveTextContent("A sale counts in GSTR-1 only after this step.");
    expect(screen.queryByRole("region", { name: "What to do next" })).toBeNull();
  });

  it("adds every ready file with one press and leaves the ones that need the seller", async () => {
    open([file("a"), file("b"), file("c")], { c: blocked("rows_undecided", "Decide the held rows first.") });
    const panel = await next();
    expect(await panel.findByText("2 files ready to add to your returns")).toBeInTheDocument();
    expect(panel.getByText("1 held row needs your decision.")).toBeInTheDocument();
    expect(panel.getByRole("link", { name: "Decide" })).toHaveAttribute("href", "/b/b-1/uploads/runs/r-c/held");
    for (const id of ["a", "b"]) server.reply(`POST ${B}/runs/r-${id}/confirm`, { status: 200, body: { run_id: `r-${id}`, documents: 1, lines: 1, accepted_changes: 0, skipped_changes: 0 } });
    fireEvent.click(panel.getByRole("button", { name: "Add all 2 to my returns" }));
    expect(await panel.findByText("2 files were added to your returns.")).toBeInTheDocument();
    expect(posts(`${B}/runs/r-c/confirm`)).toHaveLength(0);
  });

  it("asks for last year's turnover band once for all the files it stops", async () => {
    const short = blocked("hsn_too_short", "Some HSN codes are too short.", [{ code: "hsn_band_missing", label: "Not set." }]);
    open([file("a"), file("b")], { a: short, b: short });
    const panel = await next();
    expect(await panel.findByText("2 files need last year's turnover band")).toBeInTheDocument();
    expect(panel.getAllByRole("link")).toHaveLength(1);
    expect(panel.queryByRole("button")).toBeNull();
  });

  it("says everything is in the returns once nothing waits", async () => {
    open([file("a", { staged_run_ids: [] })]);
    expect(await (await next()).findByText("Everything you added is in your returns")).toBeInTheDocument();
  });

  it("still links to the return when one file needs the seller", async () => {
    open([file("a", { staged_run_ids: [] }), file("c")], { c: blocked("rows_undecided", "Decide the held rows first.") });
    const panel = await next();
    expect(await panel.findByText("1 file is in your returns")).toBeInTheDocument();
    expect(panel.getByRole("link", { name: "Open GST filing" })).toBeInTheDocument();
  });

  it("names a zip whose files were not all used", async () => {
    open([file("z", { staged_run_ids: [], run_ids: [], warnings: ["fees.csv was not used."] })]);
    expect(await (await next()).findByText("fees.csv was not used.")).toBeInTheDocument();
  });

  it("links a file that needs the seller to its own page, and leaves a duplicate out (#949)", async () => {
    const earlier = { upload_id: "u-a", file_name: "a.csv", created_at: "2026-11-02T10:00:00Z", section: "amazon", zip_name: null, kind: "same_file" };
    open([file("bad", { status: "rejected", run_ids: [], staged_run_ids: [], reject_reason: "unknown_layout", reject_message: "Not one of its reports." }), file("dup", { repeat_of: earlier })]);
    const panel = await next();
    expect(await panel.findByRole("link", { name: "See it" })).toHaveAttribute("href", "/b/b-1/uploads/amazon");
    expect(panel.queryByText(/ready to add/)).toBeNull();
    expect(server.paths().some((p) => p.endsWith("/confirm-check"))).toBe(false);
  });

  it("offers no adding to a role that cannot upload", async () => {
    open([file("a")], {}, "ca", "/b/b-1/uploads/amazon");
    await screen.findAllByText("a.csv");
    expect(screen.queryByRole("button", { name: /my returns$/ })).toBeNull();
    expect(screen.queryByRole("region", { name: "What to do next" })).toBeNull(); // nothing to say, so no empty panel
    expect(server.paths().some((p) => p.endsWith("/confirm-check"))).toBe(false);
  });
});

describe("files an earlier version read (#935)", () => {
  it("are read again once, on their own, and the page says so", async () => {
    open([file("a", { read_again: true }), file("b", { read_again: true }), file("c")]);
    server.reply(`POST ${B}/uploads/read-again`, { status: 200, body: { files: 2 } });
    expect(await screen.findByText(/Kartaa has been updated since you added 2 of these files\./)).toBeInTheDocument();
    await waitFor(() => expect(posts(`${B}/uploads/read-again`)).toHaveLength(1));
  });

  it("are not asked for by a role that cannot upload", async () => {
    open([file("a", { read_again: true })], {}, "ca", "/b/b-1/uploads/amazon");
    await screen.findAllByText("a.csv");
    expect(posts(`${B}/uploads/read-again`)).toHaveLength(0);
  });
});
