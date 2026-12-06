import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { inTab, matches, pageTitle, showClientView, statusChip, type Client, type ClientReturn } from "../../src/screens/clients/clients";
import { fakeApi } from "./fakeApi";

const REFRESH = "/api/v1/auth/refresh";
const ME = "/api/v1/me/businesses";
const CLIENTS = "/api/v1/me/clients";

const ret = (form: ClientReturn["form"], form_name: string, period_label: string, due_date: string | null): ClientReturn => ({ instance_id: null, form, form_name, period_label, due_date });
const client = (over: Partial<Client> & { business_id: string; display_name: string }): Client => ({
  gstin: "19AAAAA0000A1Z5",
  role: "ca",
  filing_frequency: "monthly",
  status: "on_track",
  overdue_count: 0,
  overdue: [],
  next_due: ret("GSTR3B", "GSTR-3B", "Nov 2026", "2026-12-20"),
  days_to_next_due: 13,
  ...over,
}) as Client;

const CLIENT_LIST = [
  client({ business_id: "b-2", display_name: "Bose Electricals", status: "overdue", overdue_count: 2,
    overdue: [ret("GSTR1", "GSTR-1", "Oct 2026", "2026-11-11"), ret("GSTR3B", "GSTR-3B", "Oct 2026", "2026-11-20")] }),
  client({ business_id: "b-3", display_name: "Mehta Textiles", gstin: "19AAAAA1111A1Z5", status: "due_soon", days_to_next_due: 4,
    next_due: ret("GSTR1", "GSTR-1", "Nov 2026", "2026-12-11") }),
  client({ business_id: "b-1", display_name: "Demo Traders", role: "owner" }),
  client({ business_id: "b-4", display_name: "Paul Crafts", gstin: null, filing_frequency: null, status: "setup_needed", next_due: null, days_to_next_due: null }),
];
const memberships = CLIENT_LIST.map((c) => ({ business_id: c.business_id, display_name: c.display_name, gstin: c.gstin, role: c.role }));
const me = (on: boolean) => ({ status: 200, body: { businesses: memberships, is_support: false, features: { client_workspace: on } } });

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
});
afterEach(() => vi.unstubAllGlobals());

function open(path: string) {
  window.history.replaceState(null, "", path);
  render(<App />);
}

describe("the client view switch", () => {
  it("is off by default: /clients is not found, no button, and the data is never asked for", async () => {
    server.reply(ME, me(false));
    open("/clients");
    expect(await screen.findByRole("link", { name: "Go to your businesses" })).toBeInTheDocument();
    expect(server.paths()).not.toContain(CLIENTS);
  });

  it("shows the business-list error, not a not-found page, when that list fails", async () => {
    server.reply(ME, { status: 500 }, { status: 500 }, { status: 500 }, { status: 500 });
    open("/clients");
    expect(await screen.findByText(/Something went wrong on our side/, {}, { timeout: 8000 })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Go to your businesses" })).toBeNull();
  }, 10000);

  it("hides the button on Your businesses while off", async () => {
    server.reply(ME, me(false));
    open("/businesses");
    expect(await screen.findByText("Demo Traders")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Open client view" })).toBeNull();
  });

  it("shows the button on Your businesses while on", async () => {
    server.reply(ME, me(true));
    open("/businesses");
    expect(await screen.findByRole("link", { name: "Open client view" })).toHaveAttribute("href", "/clients");
  });
});

describe("the client view", () => {
  beforeEach(() => {
    server.reply(ME, me(true));
    server.reply(CLIENTS, { status: 200, body: { today: "2026-12-07", clients: CLIENT_LIST, truncated: false } });
  });

  it("lists every client with its next due return, overdue count and status, late ones first", async () => {
    open("/clients");
    expect(await screen.findByRole("heading", { name: "Clients" })).toBeInTheDocument();
    const rows = within(await screen.findByRole("table")).getAllByRole("row").slice(1);
    expect(rows.map((r) => within(r).getByText(/Bose|Mehta|Demo|Paul/).textContent)).toEqual(["Bose Electricals", "Mehta Textiles", "Demo Traders", "Paul Crafts"]);
    expect(within(rows[0]).getByText("Overdue")).toHaveClass("chip-bad");
    expect(within(rows[0]).getByText("2")).toBeInTheDocument();
    expect(within(rows[1]).getByText("Due in 4 days")).toHaveClass("chip-warn");
    expect(within(rows[1]).getByText("11-Dec-2026")).toBeInTheDocument();
    expect(within(rows[2]).getByText("On track")).toHaveClass("chip-ok");
    expect(within(rows[3]).getByText("Set up needed")).toBeInTheDocument();
    expect(within(rows[3]).getByText("No GSTIN yet")).toBeInTheDocument();
    // Open goes into the business: GST filing, or Home when it still needs setting up.
    expect(within(rows[0]).getByRole("link", { name: "Open Bose Electricals" })).toHaveAttribute("href", "/b/b-2/filing");
    expect(within(rows[3]).getByRole("link", { name: "Open Paul Crafts" })).toHaveAttribute("href", "/b/b-4/home");
  });

  it("filters by tab and by search", async () => {
    open("/clients");
    await screen.findByRole("table");
    fireEvent.click(screen.getByRole("button", { name: /^Overdue/ }));
    expect(within(screen.getByRole("table")).getAllByRole("row")).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: /^All/ }));
    fireEvent.change(screen.getByLabelText("Search name or GSTIN"), { target: { value: "1111" } });
    expect(await screen.findByText("Mehta Textiles")).toBeInTheDocument();
    await vi.waitFor(() => expect(within(screen.getByRole("table")).getAllByRole("row")).toHaveLength(2));
  });
});

describe("client view rules", () => {
  it("names the page and decides when to offer it", () => {
    expect(pageTitle(["owner", "ca"])).toBe("Clients");
    expect(pageTitle(["owner", "admin"])).toBe("All businesses");
    expect(showClientView(["ca"])).toBe(true);
    expect(showClientView(["owner"])).toBe(false);
    expect(showClientView(["owner", "billing"])).toBe(false);
    expect(showClientView(["owner", "admin"])).toBe(true);
  });

  it("words the chip and the tabs", () => {
    const c = CLIENT_LIST[1];
    expect(statusChip({ ...c, days_to_next_due: 0 }).text).toBe("Due today");
    expect(statusChip({ ...c, days_to_next_due: 1 }).text).toBe("Due tomorrow");
    expect(statusChip({ ...c, status: "unavailable" })).toEqual({ text: "Couldn't load", tone: "warn" });
    expect(inTab(CLIENT_LIST[0], "overdue")).toBe(true);
    expect(inTab(CLIENT_LIST[2], "week")).toBe(false);
    expect(inTab(CLIENT_LIST[3], "setup")).toBe(true);
    expect(matches(CLIENT_LIST[1], "mehta tex")).toBe(true);
    expect(matches(CLIENT_LIST[1], "bose")).toBe(false);
  });
});
