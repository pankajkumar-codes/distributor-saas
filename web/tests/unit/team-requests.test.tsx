import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { teamRoutes } from "../../src/team/routes";
import { fakeApi } from "./fakeApi";

vi.mock("../../src/site", () => ({ TEAM_SITE: true }));

// Customers' support requests in the internal area (#821, D-188).
const LIST = "/api/v1/support/requests";
const ONE = `${LIST}/r-1`;
const row = (over = {}) => ({
  id: "r-1", business_id: "b-1", business_name: "Vashi Essentials", category: "invoice", category_label: "Creating or sending an invoice",
  subject: "Finalise fails", status: "open", created_at: "2026-12-26T05:00:00Z", last_message_at: "2026-12-26T06:00:00Z", last_author: "customer", ...over,
});
const page = (requests: object[], next: { at: string; id: string } | null = null) => ({
  status: 200, body: { requests, next_before_at: next?.at ?? null, next_before_id: next?.id ?? null },
});
const ASKED = { id: "m-1", author: "customer", body: "The button shows an error.\nLine two.", created_at: "2026-12-26T05:00:00Z" };
const thread = (over = {}, messages: object[] = [ASKED]) => ({
  status: 200, body: { request: { ...row(over), requester_email: "asha@shop.example", closed_at: null }, messages },
});
const down = { status: 503, body: { error: { code: "unavailable", message: "Try again in a minute." } } };

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
});
afterEach(() => vi.unstubAllGlobals());

function openAs(role: "support" | "marketing", path: string) {
  const me = { status: 200, body: { email: "me@co.example", role, areas: role === "support" ? ["support"] : ["numbers", "emails"], two_step_on: true } };
  server.reply("/api/v1/auth/refresh", { status: 200, body: { access_token: "t", expires_in: 3600 } });
  server.reply("/api/v1/staff/me", me, me);
  window.history.replaceState(null, "", path);
  render(<App routes={teamRoutes} />);
}
const queries = () => server.sent.filter((s) => s.path === LIST).map((s) => new URL(s.url).search);
const posts = (path: string) => server.sent.filter((s) => s.path === path && s.method === "POST").map((s) => s.body!);
const write = (text: string) => fireEvent.change(screen.getByLabelText("Your reply"), { target: { value: text } });
const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

describe("the list", () => {
  it("starts with the requests that need a reply", async () => {
    server.reply(LIST, page([row()]));
    openAs("support", "/requests");
    const link = await screen.findByRole("link", { name: /Finalise fails/ });
    expect(link).toHaveAttribute("href", "/requests/r-1");
    expect(link).toHaveTextContent("Vashi Essentials · Creating or sending an invoice · last message 26-Dec-2026, 11:30 from the customer");
    expect(screen.getByRole("button", { name: "Needs a reply" })).toHaveAttribute("aria-pressed", "true");
    expect(queries()).toEqual(["?status=open"]);
  });

  it("filters, and keeps the filter in the address", async () => {
    server.reply(LIST, page([]), page([row({ status: "closed", last_author: "staff" })]), page([]));
    openAs("support", "/requests");
    expect(await screen.findByText("Nothing is waiting for a reply.")).toBeInTheDocument();
    press("Solved");
    expect(await screen.findByRole("link", { name: /from us/ })).toBeInTheDocument();
    expect(window.location.search).toBe("?show=closed");
    press("All");
    expect(await screen.findByText("No customer has raised a request yet.")).toBeInTheDocument();
    expect(queries()).toEqual(["?status=open", "?status=closed", ""]);
  });

  it("shows more from where the last page ended", async () => {
    server.reply(LIST, page([row()], { at: "2026-12-26T06:00:00Z", id: "r-1" }), page([row({ id: "r-2", subject: "Older one" })]));
    openAs("support", "/requests");
    await screen.findByRole("link", { name: /Finalise fails/ });
    press("Show more");
    expect(await screen.findByRole("link", { name: /Older one/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Finalise fails/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show more" })).toBeNull();
    const q = new URLSearchParams(queries()[1]);
    expect([q.get("before_at"), q.get("before_id")]).toEqual(["2026-12-26T06:00:00Z", "r-1"]);
  });

  it("asks for nothing when the role doesn't include support", async () => {
    openAs("marketing", "/requests");
    expect(await screen.findByRole("heading", { name: "Your role doesn't include this page" })).toBeInTheDocument();
    expect(queries()).toEqual([]);
  });
});

describe("one request", () => {
  it("shows who raised it and every message", async () => {
    server.reply(ONE, thread());
    openAs("support", "/requests/r-1");
    expect(await screen.findByRole("heading", { name: "Finalise fails" })).toBeInTheDocument();
    expect(screen.getByText(/raised 26-Dec-2026, 10:30 by asha@shop\.example/)).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Messages" })).toHaveTextContent("Customer · 26-Dec-2026, 10:30The button shows an error.");
    expect(screen.getByRole("button", { name: "Send reply" })).toBeDisabled();
  });

  it("sends a reply and shows it", async () => {
    server.reply(`GET ${ONE}`, thread());
    server.reply(`POST ${ONE}/messages`, thread({ status: "answered" }, [ASKED, { ...ASKED, id: "m-2", author: "staff", body: "Fixed now." }]));
    openAs("support", "/requests/r-1");
    await screen.findByLabelText("Your reply");
    write("  Fixed now. ");
    press("Send reply");
    expect(await screen.findByText("Reply sent. The customer sees it in Kartaa.")).toBeInTheDocument();
    expect(screen.getByText("Fixed now.")).toBeInTheDocument();
    expect(screen.getByText("Replied")).toBeInTheDocument();
    expect(screen.getByLabelText("Your reply")).toHaveValue("");
    expect(posts(`${ONE}/messages`)).toEqual([{ message_id: expect.stringMatching(/^[0-9a-f-]{36}$/), message: "Fixed now." }]);
  });

  it("keeps the text when sending fails; the same text goes again as the same message, changed text as a new one", async () => {
    server.reply(`GET ${ONE}`, thread());
    server.reply(`POST ${ONE}/messages`, down, down, down);
    openAs("support", "/requests/r-1");
    await screen.findByLabelText("Your reply");
    write("Fixed now.");
    for (const n of [1, 2, 3]) {
      if (n === 3) write("Fixed now, please reload.");
      press("Send reply");
      await waitFor(() => expect(posts(`${ONE}/messages`)).toHaveLength(n));
      await waitFor(() => expect(screen.getByRole("button", { name: "Send reply" })).toBeEnabled());
    }
    const [a, b, c] = posts(`${ONE}/messages`);
    expect(b.message_id).toBe(a.message_id);
    expect(c.message_id).not.toBe(a.message_id);
    expect(screen.getByLabelText("Your reply")).toHaveValue("Fixed now, please reload.");
  });

  it("marks it solved, and opens it again", async () => {
    server.reply(`GET ${ONE}`, thread());
    server.reply(`POST ${ONE}/status`, thread({ status: "closed" }), thread());
    openAs("support", "/requests/r-1");
    await screen.findByLabelText("Your reply");
    press("Mark as solved");
    expect(await screen.findByLabelText("This request is solved")).toBeInTheDocument();
    // Solved (#844): a banner with Reopen beside it, and the reply box greyed out until it is reopened
    const banner = screen.getByLabelText("This request is solved");
    expect(screen.getByLabelText("Reopen the request to reply")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Send reply" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Mark as solved" })).toBeNull();
    fireEvent.click(within(banner).getByRole("button", { name: "Reopen" }));
    expect(await screen.findByText(/back under Needs a reply/)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByLabelText("Your reply")).toHaveFocus());
    expect(screen.queryByLabelText("This request is solved")).toBeNull();
    expect(posts(`${ONE}/status`)).toEqual([{ status: "closed" }, { status: "open" }]);
  });

  it("says so when the request is gone", async () => {
    server.reply(ONE, { status: 404, body: { error: { code: "not_found", message: "not_found" } } });
    openAs("support", "/requests/r-1");
    expect(await screen.findByRole("heading", { name: "This request isn't here" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Support requests" })).toHaveAttribute("href", "/requests");
  });
});
