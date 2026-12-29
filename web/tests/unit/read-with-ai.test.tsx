import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { fakeApi } from "./fakeApi";

// Scans and photos of the seller's own invoices, read by AI from the ordinary upload or a zip (#957).
const B = "/api/v1/b/b-1";
type Ai = { state: string; message: string; looks: string | null; drafts: { id: string; doc_number: string | null }[]; can_ask: boolean };
const ai = (state: string, over: Partial<Ai> = {}): Ai => ({ state, message: `Words for ${state}.`, looks: null, drafts: [], can_ask: false, ...over });
const scan = (id: string, at: Ai) => ({
  id: `u-${id}`, section: "own_invoices_pdf", file_name: `${id}.pdf`, size_bytes: 9, status: "rejected", reject_reason: "no_text_layer", reject_message: "This looks like a scan.",
  run_id: null, run_ids: [], staged_run_ids: [], raw_available: true, warnings: [], repeat_of: null, read_again: false, created_at: "2026-11-02T10:00:00Z", can_mark_non_gst: true, can_add_to_purchases: true, ai: at,
});

let server: ReturnType<typeof fakeApi>;
function open(files: ReturnType<typeof scan>[], { enabled = true, left = 280, role = "owner", path = "/b/b-1/uploads/own-invoices" } = {}) {
  resetSessionForTests();
  server = fakeApi();
  server.reply("/api/v1/auth/refresh", { status: 200, body: { access_token: "t", expires_in: 3600 } });
  server.reply("/api/v1/me/businesses", { status: 200, body: { businesses: [{ business_id: "b-1", display_name: "Vaashi Essentials", gstin: null, role }] } });
  server.reply(`${B}/channels`, { status: 200, body: { amazon: false, flipkart: false, meesho: false, own_invoices: true, answered: true } });
  const nine = (body: unknown) => Array.from({ length: 9 }, () => ({ status: 200, body }));
  // The page asks for its two lists in turn: Excel sheets, then PDFs.
  server.reply(`${B}/uploads`, ...nine(null).flatMap(() => [{ status: 200, body: { uploads: [] } }, { status: 200, body: { uploads: files } }]));
  server.reply(`${B}/own-ai-status`, ...nine({ enabled, reads_left: left }));
  server.reply(`${B}/own-ai-files`, ...nine({ files: [], has_more: false }));
  server.reply(`${B}/own-ai-drafts`, ...nine({ drafts: [], has_more: false }));
  window.history.replaceState(null, "", path);
  render(<App />);
}
afterEach(() => vi.unstubAllGlobals());
const next = async () => within(await screen.findByRole("region", { name: "What to do next" }));
const asked = () => server.sent.filter((s) => s.path === `${B}/uploads/ask-ai`).map((s) => s.body);

describe("scans read by AI from the upload pages", () => {
  it("says who reads a scan before a file is chosen", async () => {
    open([]);
    expect(await screen.findByText(/Scans you upload are read by AI inside AWS in India, and are not used to train it/)).toBeInTheDocument();
  });

  it("says it on the zip upload too", async () => {
    open([], { path: "/b/b-1/uploads" });
    expect(await screen.findByText(/Scans you upload are read by AI/)).toBeInTheDocument();
  });

  it("does not say it while AI is off", async () => {
    open([], { enabled: false });
    await screen.findByText("No files yet. Add one above.");
    expect(screen.queryByText(/Scans you upload are read by AI/)).toBeNull();
  });

  it("links the invoice AI read to its check, and asks no purchase question about a sale", async () => {
    open([scan("a", ai("to_check", { looks: "sale", drafts: [{ id: "d-1", doc_number: "VE-7" }] })), scan("b", ai("reading"))]);
    const panel = await next();
    expect(panel.getByRole("link", { name: "Check it" })).toHaveAttribute("href", "/b/b-1/uploads/ai/d-1");
    expect(panel.getByText("Reading 1 file")).toBeInTheDocument();
    expect(screen.getByText("AI is reading")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: /purchase bills/ })).toBeNull();
    const row = screen.getByText("a.pdf", { selector: "summary b" });
    fireEvent.click(row);
    const details = row.closest("details")!;
    details.open = true;
    fireEvent(details, new Event("toggle"));
    expect(await screen.findByRole("link", { name: "Check invoice VE-7" })).toHaveAttribute("href", "/b/b-1/uploads/ai/d-1");
    expect(screen.getByRole("button", { name: "It's a non-GST invoice, leave it out" })).toBeInTheDocument();
  });

  it("asks AI for all the waiting scans with one press, and says what is left of the month", async () => {
    open([scan("a", ai("not_asked", { can_ask: true })), scan("b", ai("not_asked", { can_ask: true }))]);
    const panel = await next();
    expect(panel.getByText("2 scans wait for you to ask AI")).toBeInTheDocument();
    expect(await panel.findByText(/280 reads are left\./)).toBeInTheDocument();
    server.reply(`POST ${B}/uploads/ask-ai`, { status: 202, body: { sent: 2 } });
    fireEvent.click(panel.getByRole("button", { name: "Read 2 scans with AI" }));
    await waitFor(() => expect(asked()).toEqual([{ upload_ids: ["u-a", "u-b"] }]));
  });

  it("offers nothing to press when the reads of the month are used up", async () => {
    open([scan("a", ai("not_asked", { can_ask: true }))], { left: 0 });
    await waitFor(async () => expect((await next()).getByRole("button", { name: "Read 1 scan with AI" })).toBeDisabled());
  });

  it("offers a scan that was not read to be typed in, and keeps one left out in its own list", async () => {
    open([scan("a", ai("not_read", { can_ask: true, drafts: [{ id: "d-2", doc_number: null }] })), scan("b", ai("set_aside"))]);
    const panel = await next();
    expect(panel.getByRole("link", { name: "Type it in" })).toHaveAttribute("href", "/b/b-1/uploads/ai/d-2");
    expect(panel.queryByText("b.pdf")).toBeNull();
    expect(screen.getByRole("button", { name: "Left out 1" })).toBeInTheDocument();
  });
});
