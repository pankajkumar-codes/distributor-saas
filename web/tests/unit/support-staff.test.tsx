import { render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { msUntilFirst } from "../../src/screens/settings/SupportPage";
import { teamRoutes } from "../../src/team/routes";
import { fakeApi } from "./fakeApi";

vi.mock("../../src/site", () => ({ TEAM_SITE: true })); // they sign in only on the company's own site (D-187)

// Support staff's side of the web (LLD-2 §6.2): their list of businesses and the banner.
const REFRESH = "/api/v1/auth/refresh";
const ME = "/api/v1/me/businesses";
const GRANTS = "/api/v1/support/grants";
const HOME = "/api/v1/b/b-1/home";
const grant = { grant_id: "g-1", business_id: "b-1", business_name: "Vashi Essentials", expires_at: "2099-10-25T08:50:00Z", given_by: "asha@shop.example", reason: "Return looks wrong", sections: ["returns"] };
const support = { status: 200, body: { businesses: [], is_support: true } };
const home = {
  status: 200,
  body: { greeting_name: null, checklist: { done: 0, total: 0, items: [] }, filing: null, hub: null, insights: null, attention: [] },
};

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
});
afterEach(() => vi.unstubAllGlobals());

function open(path: string) {
  window.history.replaceState(null, "", path);
  render(<App routes={teamRoutes} />);
}

describe("support staff reading filing (returns.view)", () => {
  const RETURNS = "/api/v1/b/b-1/returns";
  const list = {
    status: 200,
    body: {
      fy: "2026-27",
      filing_frequency: "monthly",
      returns: [
        { instance_id: "i-1", form: "GSTR1", period: "2026-10", period_label: "October 2026", period_start: "2026-10-01", period_end: "2026-10-31", due_date: null, due_date_confirmed: false, due_date_source_url: null, status: "open" },
      ],
    },
  };
  const signedInAsSupport = () => {
    server.reply(ME, support);
    server.reply(GRANTS, { status: 200, body: { grants: [grant] } });
  };

  it("opens Filing home and shows the list, as the server allows it", async () => {
    signedInAsSupport();
    server.reply(RETURNS, list, list);
    open("/b/b-1/filing");
    expect(await screen.findByRole("table")).toBeInTheDocument();
    expect(screen.getByText("October 2026")).toBeInTheDocument();
  });

  it("keeps the ways to change or fetch something off Filing home, and opens the return and the worksheet", async () => {
    signedInAsSupport();
    server.reply(RETURNS, list, list);
    open("/b/b-1/filing");
    expect(await screen.findByRole("link", { name: "Open GSTR-1 for October 2026" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Change how often you file" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Mark as completed/ })).toBeNull();
  });

  it("starts on what the owner shared, why and by whom, and reads nothing of the business to say it", async () => {
    signedInAsSupport();
    open("/b/b-1/home");
    const shared = await screen.findByRole("region", { name: "What the customer shared with you" });
    expect(within(shared).getAllByRole("link").map((l) => l.getAttribute("href"))).toEqual(["/b/b-1/filing"]);
    expect(screen.getByText("They need help with: Return looks wrong")).toBeInTheDocument();
    expect(screen.getByText(/Access given by asha@shop\.example\./)).toBeInTheDocument();
    expect(server.paths().filter((p) => p.startsWith("/api/v1/b/"))).toEqual([]);
  });

  it("says so when nothing is shared yet", async () => {
    server.reply(ME, support);
    server.reply(GRANTS, { status: 200, body: { grants: [{ ...grant, sections: [] }] } });
    open("/b/b-1/home");
    expect(await screen.findByText(/haven't chosen what to share/)).toBeInTheDocument();
  });

  it("shows only what was shared in the menu, no search, a way back, and whose account signs out", async () => {
    signedInAsSupport();
    server.reply(RETURNS, list, list);
    open("/b/b-1/filing");
    await screen.findByRole("table");
    expect(screen.getByRole("link", { name: "Back to team site" })).toHaveAttribute("href", "/support");
    expect(screen.getByRole("button", { name: "Sign out of team account" })).toBeInTheDocument();
    for (const name of ["Customers", "Products", "Purchase invoices", "Settings", "New invoice"]) expect(screen.queryByRole("link", { name })).toBeNull();
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.queryByText(/practice/i)).toBeNull();
  });

  it.each(["customers", "products", "documents", "drafts", "purchases", "uploads", "settings", "settings/numbering"])("says %s wasn't shared, and asks the server for none of it", async (page) => {
    signedInAsSupport();
    open(`/b/b-1/${page}`);
    expect(await screen.findByRole("heading", { name: "The customer didn't share this part" })).toBeInTheDocument();
    expect(screen.getByText(/They shared GST filing\./)).toBeInTheDocument();
    expect(server.paths().filter((p) => p.startsWith("/api/v1/b/"))).toEqual([]);
  });

  it("keeps billing turned away from Filing home, without asking for the list", async () => {
    server.reply(ME, { status: 200, body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: null, role: "billing" }] } });
    open("/b/b-1/filing");
    expect(await screen.findByText("You don't have access to this page")).toBeInTheDocument();
    expect(server.paths()).not.toContain(RETURNS);
  });
});

describe("a business opened under a grant", () => {
  it("shows the read-only banner with the end time on a business opened under a grant", async () => {
    server.reply(ME, support);
    server.reply(GRANTS, { status: 200, body: { grants: [grant] } });
    server.reply(HOME, home);
    open("/b/b-1/home");
    expect(await screen.findByText("Support view · read-only · ends 25-Oct-2099, 14:20")).toBeInTheDocument();
    expect(screen.getAllByText("Vashi Essentials")[0]).toBeInTheDocument();
    // A support user's Settings has no Support access link (owners and admins only).
    expect(screen.queryByRole("link", { name: "Support access" })).toBeNull();
  });

  it("shows no banner to a member", async () => {
    server.reply(ME, { status: 200, body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: null, role: "owner" }], is_support: false } });
    server.reply(HOME, home);
    open("/b/b-1/home");
    expect((await screen.findAllByText("Vashi Essentials"))[0]).toBeInTheDocument();
    expect(screen.queryByText(/Support view/)).toBeNull();
    expect(server.paths()).not.toContain(GRANTS);
  });

  it("refetches just after the first end still ahead", () => {
    const now = Date.parse("2026-11-03T10:00:00Z");
    expect(msUntilFirst(["2026-11-03T09:00:00Z", "2026-11-03T10:00:05Z", "2026-11-03T11:00:00Z"], now)).toBe(6000);
    expect(msUntilFirst(["2026-11-03T09:00:00Z"], now)).toBe(false);
    expect(msUntilFirst(["2099-01-01T00:00:00Z"], now)).toBe(2 ** 31 - 1);
  });
});
