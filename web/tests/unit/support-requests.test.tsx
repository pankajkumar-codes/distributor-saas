import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { HELP_GROUPS } from "../../src/screens/help/helpContent";
import { answersFor, SUPPORT_CATEGORIES } from "../../src/screens/help/supportCategories";
import { FEATURES_OFF } from "../../src/auth/useFeatures";
import { fakeApi } from "./fakeApi";

// Support requests inside Kartaa (issue #812): pick a problem, read the matching Help answers, then write; follow
// the status and our reply; reply again or mark it solved.
const REFRESH = "/api/v1/auth/refresh";
const BUSINESSES = "/api/v1/me/businesses";
const LIST = "GET /api/v1/b/b-1/support/requests";
const CREATE = "POST /api/v1/b/b-1/support/requests";
const ONE = "GET /api/v1/b/b-1/support/requests/r-1";
const REPLY = "POST /api/v1/b/b-1/support/requests/r-1/messages";
const CLOSE = "POST /api/v1/b/b-1/support/requests/r-1/close";
const REOPEN = "POST /api/v1/b/b-1/support/requests/r-1/reopen";

const businesses = (role = "owner") => ({
  status: 200,
  body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: "19ABCDE1234F1Z5", role }], features: {} },
});
const request = (over: object = {}) => ({
  id: "r-1", category: "invoices", category_label: "Creating or sending an invoice", subject: "Finalise fails",
  status: "open", created_at: "2026-12-26T10:00:00Z", last_message_at: "2026-12-26T10:00:00Z", last_author: "customer",
  closed_at: null, mine: true, ...over,
});
const msg = (over: object = {}) => ({ id: "m-1", author: "customer", body: "It shows an error.", created_at: "2026-12-26T10:00:00Z", mine: true, ...over });
const thread = (r: object = {}, messages = [msg()]) => ({ status: 200, body: { request: request(r), messages } });

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
});
afterEach(() => vi.unstubAllGlobals());

function open(path: string, role = "owner") {
  server.reply(BUSINESSES, businesses(role), businesses(role), businesses(role), businesses(role));
  window.history.replaceState(null, "", path);
  render(<App />);
}

describe("the category list", () => {
  it("names only Help answers that exist, with codes the server takes", () => {
    const ids = new Set(HELP_GROUPS.flatMap((g) => g.answers.map((a) => a.id)));
    const codes = SUPPORT_CATEGORIES.map((c) => c.code);
    expect(new Set(codes).size).toBe(codes.length);
    for (const c of SUPPORT_CATEGORIES) {
      expect(c.code).toMatch(/^[a-z][a-z_]{1,39}$/);
      expect(c.label.length).toBeLessThanOrEqual(80);
      for (const id of c.answers) expect(ids, `${c.code} -> ${id}`).toContain(id);
    }
  });

  it("leaves out an answer whose switch is off", () => {
    const purchases = SUPPORT_CATEGORIES.find((c) => c.code === "purchases")!;
    const off = answersFor(purchases, FEATURES_OFF).map((a) => a.id);
    expect(off).not.toContain("gstr2b");
    expect(answersFor(purchases, { ...FEATURES_OFF, gstr2b: true }).map((a) => a.id)).toContain("gstr2b");
  });
});

describe("support requests", () => {
  it("shows the matching answers first, then sends the request once", async () => {
    server.reply(CREATE, { status: 201, body: thread().body });
    server.reply(ONE, thread());
    open("/b/b-1/help/requests/new");
    fireEvent.click(await screen.findByRole("button", { name: /Creating or sending an invoice/ }));
    expect(screen.getByRole("heading", { name: "These may answer it" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Send to Kartaa support" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "I still need help" }));
    fireEvent.click(screen.getByRole("button", { name: "Send to Kartaa support" }));
    expect(await screen.findByText("Write a few words about the problem.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("In a few words"), { target: { value: " Finalise fails " } });
    fireEvent.change(screen.getByLabelText(/What were you trying to do/), { target: { value: "It shows an error." } });
    fireEvent.click(screen.getByRole("button", { name: "Send to Kartaa support" }));
    expect(await screen.findByText("Sent. We'll reply here and email you.")).toBeInTheDocument();
    const posts = server.sent.filter((s) => s.method === "POST" && s.path === "/api/v1/b/b-1/support/requests");
    expect(posts).toHaveLength(1);
    expect(posts[0].body).toEqual({
      category: "invoices", category_label: "Creating or sending an invoice", subject: "Finalise fails", message: "It shows an error.",
    });
    expect(posts[0].headers.get("idempotency-key")).toBeTruthy();
  });

  it("goes straight to the form for a category with no answers", async () => {
    open("/b/b-1/help/requests/new");
    fireEvent.click(await screen.findByRole("button", { name: /Something failed or showed an error/ }));
    expect(screen.getByLabelText("In a few words")).toBeInTheDocument();
  });

  it("lists requests with who has the next move", async () => {
    server.reply(LIST, { status: 200, body: { requests: [request({ status: "answered", last_author: "staff" }), request({ id: "r-2", status: "closed", subject: "Old one", mine: false })] } });
    open("/b/b-1/help/requests");
    expect(await screen.findByText("Kartaa support replied")).toBeInTheDocument();
    expect(screen.getByText("Solved")).toBeInTheDocument();
    expect(screen.getByText(/raised by a team member/)).toBeInTheDocument();
  });

  it("shows our reply, sends a new message and marks it solved", async () => {
    const answered = thread({ status: "answered", last_author: "staff" }, [msg(), msg({ id: "m-2", author: "staff", body: "Fixed, try again.", mine: false })]);
    server.reply(ONE, answered);
    server.reply(REPLY, thread({}, [...answered.body.messages, msg({ id: "m-3", body: "Thanks" })]));
    server.reply(CLOSE, thread({ status: "closed", closed_at: "2026-12-26T11:00:00Z" }));
    open("/b/b-1/help/requests/r-1");
    expect(await screen.findByText("Fixed, try again.")).toBeInTheDocument();
    expect(screen.getByText(/^Kartaa support ·/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Add a message"), { target: { value: "Thanks" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("Sent. We'll reply here and email you.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Mark as solved" }));
    expect(await screen.findByLabelText("This request is solved")).toHaveTextContent(/Solved/);
    expect(screen.queryByText("Sent. We'll reply here and email you.")).toBeNull();
  });

  it("a solved request: a Solved banner with Reopen beside it, a greyed box, and Reopen puts the cursor in the box", async () => {
    server.reply(ONE, thread({ status: "closed", closed_at: "2026-12-26T11:00:00Z" }));
    server.reply(REOPEN, thread({ status: "open" }));
    open("/b/b-1/help/requests/r-1");
    const banner = await screen.findByLabelText("This request is solved");
    expect(banner).toHaveTextContent("Marked as solved on");
    expect(screen.queryByText("Waiting for Kartaa support")).toBeNull(); // the banner replaces the small chip
    const box = screen.getByLabelText("Reopen the request to write a message");
    expect(box).toBeDisabled();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Mark as solved" })).toBeNull();
    fireEvent.click(within(banner).getByRole("button", { name: "Reopen" }));
    const open_ = await screen.findByLabelText("Add a message");
    expect(open_).toBeEnabled();
    await waitFor(() => expect(open_).toHaveFocus());
    expect(screen.queryByLabelText("This request is solved")).toBeNull();
    expect(screen.getByText(/Open again/)).toBeInTheDocument();
    expect(server.sent.filter((x) => x.method === "POST" && x.path.includes("/support/")).map((x) => x.path)).toEqual(["/api/v1/b/b-1/support/requests/r-1/reopen"]);
  });

  it("does not keep the Sent note once the request has moved on", async () => {
    server.reply(ONE, thread({ status: "closed", closed_at: "2026-12-26T11:00:00Z" }, [msg(), msg({ id: "m-2", author: "staff", body: "Done", mine: false })]));
    server.reply(BUSINESSES, businesses(), businesses(), businesses(), businesses());
    window.history.replaceState({ usr: { sent: true }, key: "x", idx: 0 }, "", "/b/b-1/help/requests/r-1");
    render(<App />);
    expect(await screen.findByText("Done")).toBeInTheDocument();
    expect(screen.queryByText("Sent. We'll reply here and email you.")).toBeNull();
  });

  it("is not offered to support viewing a business", async () => {
    open("/b/b-1/help/requests", "support");
    expect(await screen.findByText(/The link may be wrong/)).toBeInTheDocument();
    expect(server.paths()).not.toContain("/api/v1/b/b-1/support/requests");
  });

  it("is linked from the Help page", async () => {
    open("/b/b-1/help");
    const links = await screen.findAllByRole("link", { name: "Get help with a problem" });
    expect(links[0]).toHaveAttribute("href", "/b/b-1/help/requests/new");
    expect(screen.getByRole("link", { name: "Your support requests" })).toHaveAttribute("href", "/b/b-1/help/requests");
  });
});
