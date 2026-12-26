import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { formatDateTimeIst } from "../../src/format/dates";
import { fakeApi } from "./fakeApi";

const REFRESH = "/api/v1/auth/refresh";
const ME = "/api/v1/me/businesses";
const GRANTS = "/api/v1/b/b-1/support-grants";
const me = (role = "owner") => ({
  status: 200,
  body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: null, role }] },
});
const PANKAJ = { user_id: "u-1", name: "Pankaj Kumar" };
const grant = (over: Record<string, unknown> = {}) => ({
  id: "g-1",
  given_at: "2026-10-24T08:50:00Z", // 14:20 in India
  expires_at: "2026-10-25T08:50:00Z",
  given_by: PANKAJ,
  reason: "Ticket 1042",
  sections: ["customers", "invoices"],
  status: "active",
  ended_at: null,
  ended_by: null,
  pages_viewed: 3,
  ...over,
});
const past = grant({ id: "g-0", given_at: "2026-10-02T05:35:00Z", status: "revoked", ended_at: "2026-10-02T07:10:00Z", ended_by: PANKAJ, reason: null, pages_viewed: 6 });
const list = (...grants: unknown[]) => ({ status: 200, body: { grants } });

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
});
afterEach(() => vi.unstubAllGlobals());

function open(role = "owner", query = "") {
  server.reply(ME, me(role));
  window.history.replaceState(null, "", `/b/b-1/settings/support${query}`);
  render(<App />);
}
const posts = (path: string) => server.sent.filter((s) => s.path === path && s.method === "POST");

describe("support access", () => {
  it("formats instants in India's time", () => {
    expect(formatDateTimeIst("2026-10-24T08:50:00Z")).toBe("24-Oct-2026, 14:20");
    expect(formatDateTimeIst("2026-10-31T19:00:00+00:00")).toBe("01-Nov-2026, 00:30");
    expect(formatDateTimeIst("not a time")).toBe("not a time");
  });

  it("lets an owner give access with a trimmed reason and shows the server's end time", async () => {
    // One path for the list and the POST: replies go in the order the calls are made.
    server.reply(GRANTS, list(past), { status: 201, body: grant() }, list(grant(), past));
    open();
    expect(await screen.findByRole("heading", { name: "No support access right now" })).toBeInTheDocument();
    const table = screen.getByRole("table");
    expect(within(table).getByText("02-Oct-2026, 11:05")).toBeInTheDocument();
    expect(within(table).getByText("02-Oct-2026, 12:40 · ended early by Pankaj Kumar")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("What do you need help with? (optional)"), { target: { value: "  Ticket 1042 " } });
    for (const box of screen.getAllByRole("checkbox")) expect(box).not.toBeChecked(); // nothing is chosen for the owner
    fireEvent.click(screen.getByRole("button", { name: "Give support read-only access" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Choose at least one part of your business.");
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(screen.getByRole("checkbox", { name: "Customers" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Sales invoices" }));
    fireEvent.click(screen.getByRole("button", { name: "Give support read-only access" }));
    expect(screen.getByRole("dialog")).toHaveTextContent("can see only this: Customers and Sales invoices.");
    fireEvent.click(screen.getByRole("button", { name: "Yes, give access" }));
    expect(await screen.findByText(/Support can see Customers and Sales invoices until 25-Oct-2026, 14:20\./)).toBeInTheDocument();
    expect(posts(GRANTS).map((s) => s.body)).toEqual([{ sections: ["customers", "invoices"], reason: "Ticket 1042" }]);
    expect(await screen.findByText("On until 25-Oct-2026, 14:20.")).toBeInTheDocument();
    expect(screen.getByText(/Given by Pankaj Kumar on 24-Oct-2026, 14:20 · “Ticket 1042” · 3 pages viewed so far/)).toBeInTheDocument();
  });

  it("suggests, without ticking, the part a support request is about, and fills in what it was about", async () => {
    server.reply(GRANTS, list());
    open("owner", "?for=purchases&why=Bill%20not%20read");
    expect(await screen.findByLabelText("What do you need help with? (optional)")).toHaveValue("Bill not read");
    expect(screen.getAllByText("Suggested for your request")).toHaveLength(1);
    expect(screen.getByRole("checkbox", { name: "Purchase invoices" })).not.toBeChecked();
  });

  it("changes what support can see while access is on", async () => {
    server.reply(GRANTS, list(grant()), list(grant({ sections: ["customers", "returns"] })));
    server.reply(`${GRANTS}/g-1/sections`, { status: 200, body: grant({ sections: ["customers", "returns"] }) });
    open();
    fireEvent.click(await screen.findByRole("button", { name: "Change what they can see" }));
    expect(screen.getByRole("checkbox", { name: "Customers" })).toBeChecked();
    fireEvent.click(screen.getByRole("checkbox", { name: "Sales invoices" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "GST filing" }));
    fireEvent.click(screen.getByRole("button", { name: "Save what they can see" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, change it" }));
    expect(await screen.findByText(/Support can now see Customers and GST filing\./)).toBeInTheDocument();
    const put = server.sent.find((s) => s.method === "PUT")!;
    expect(put.path).toBe(`${GRANTS}/g-1/sections`);
    expect(put.body).toEqual({ sections: ["customers", "returns"] });
  });

  it("asks the owner to choose when an older access has nothing shared", async () => {
    server.reply(GRANTS, list(grant({ sections: [] })));
    open();
    expect(await screen.findByText(/They can't see anything yet/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Choose what they can see" })).toBeInTheDocument();
  });

  it("links the page to the audit log narrowed to Support access, wherever the grant shows", async () => {
    server.reply(GRANTS, list(grant(), past));
    open();
    const links = await screen.findAllByRole("link", { name: "See it in the audit log" });
    expect(links.length).toBeGreaterThanOrEqual(2); // the active card and Past access
    for (const l of links) expect(l).toHaveAttribute("href", "/b/b-1/settings/audit?kind=support");
  });

  it("ends access now, and a grant that already ended shows the list as it is", async () => {
    server.reply(GRANTS, list(grant()), list(grant({ status: "expired", ended_at: grant().expires_at })));
    server.reply(`${GRANTS}/g-1/revoke`, {
      status: 409,
      body: { error: { code: "grant_ended", message: "This support access has already ended." } },
    });
    open();
    fireEvent.click(await screen.findByRole("button", { name: "End access now" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, end access" }));
    expect(await screen.findByText("This support access has already ended.")).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "No support access right now" })).toBeInTheDocument();
    expect(within(screen.getByRole("table")).getByText("25-Oct-2026, 14:20 · expired")).toBeInTheDocument();
  });

  it("shows an admin the access but no buttons", async () => {
    server.reply(GRANTS, list(grant()));
    open("admin");
    expect(await screen.findByText("On until 25-Oct-2026, 14:20.")).toBeInTheDocument();
    expect(screen.getByText("Only an owner can give or end support access.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "End access now" })).toBeNull();
  });

  it.each(["billing", "ca"])("is not found for %s, and asks the server nothing", async (role) => {
    open(role);
    expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
    expect(server.paths()).not.toContain(GRANTS);
  });
});
