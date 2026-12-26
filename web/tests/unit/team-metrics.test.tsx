import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { change, queryFrom } from "../../src/team/MetricsPage";
import { teamRoutes } from "../../src/team/routes";
import { fakeApi } from "./fakeApi";

vi.mock("../../src/site", () => ({ TEAM_SITE: true }));

// The team metrics dashboards (D-196).
const AREAS = { owner: ["support", "numbers", "emails", "team"], marketing: ["numbers", "emails"], product: ["numbers"], support: ["support"] };
const METRICS = "/api/v1/staff/metrics";
const LIST = "/api/v1/staff/metrics/list";

const metrics = (can_see_emails: boolean) => ({
  status: 200,
  body: {
    period: { start: "2026-11-27", end: "2026-12-27" },
    previous: { start: "2026-10-28", end: "2026-11-27" },
    kpis: [
      { key: "active_businesses", label: "Active businesses", count: 12, before: 10 },
      { key: "new_signups", label: "New sign-ups", count: 5, before: 0 },
      { key: "new_businesses", label: "New businesses", count: 3, before: 3 },
      { key: "active_people", label: "People active", count: 14, before: 20 },
      { key: "invoices", label: "Invoices issued", count: 1200, before: 1000 },
      { key: "returns_prepared", label: "Returns prepared", count: 4, before: 2 },
    ],
    daily: [
      { day: "2026-12-25", businesses: 2 },
      { day: "2026-12-26", businesses: 4 },
    ],
    funnel: [
      { key: "signed_up", label: "Signed up", people: 10 },
      { key: "added_business", label: "Added a business", people: 8 },
      { key: "first_value", label: "First invoice or upload", people: 4 },
      { key: "prepared", label: "Prepared a return", people: 2 },
      { key: "filed", label: "Marked a return filed", people: 1 },
    ],
    devices: [
      { channel: "computer_browser", people: 3 },
      { channel: "phone_browser", people: 6 },
      { channel: "installed", people: 1 },
      { channel: "android_app", people: 0 },
    ],
    features: [
      { key: "invoices", label: "Made invoices", businesses: 7, before: 5 },
      { key: "gstr2b", label: "Uploaded GSTR-2B", businesses: 2, before: 0 },
    ],
    segments: [
      { key: "went_quiet", label: "Went quiet", hint: "Nothing in the last 14 days", count: 4 },
      { key: "stuck_after_setup", label: "Stuck after setup", hint: "No invoice or upload yet", count: 3 },
    ],
    retention: [
      { month: "2026-12", people: 10, active_pct: [100] },
      { month: "2026-11", people: 4, active_pct: [100, 50] },
    ],
    acquisition: {
      sources: [{ source: "google / cpc", signed_up: 3, added_business: 2, reached_first_invoice_or_upload: 1 }],
      visits_by_page: [{ key: "/", count: 40 }],
      visits_by_site: [{ key: "google.com", count: 25 }, { key: "", count: 15 }],
      visits_by_device: [{ key: "phone", count: 30 }],
      codes_sent: 6,
    },
    tips: { agreed: 3, by_source: [{ key: "signup", count: 2 }, { key: "settings", count: 1 }, { key: "ask", count: 0 }] },
    can_see_emails,
  },
});
const list = (email: string | null, tips = false) => ({
  status: 200,
  body: {
    metric: "new_businesses",
    found: 2,
    emails_shown: email !== null,
    rows: [
      { business_name: "Vaashi Essentials", signed_up: "2026-12-20", group: "both", devices: ["phone_browser"], last_active: "2026-12-26T10:00:00Z", email, tips },
      { business_name: "Second Shop", signed_up: "2026-12-21", group: "gst", devices: [], last_active: null, email: email && "two@example.com", tips: false },
    ],
  },
});

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
});
afterEach(() => vi.unstubAllGlobals());

function openAs(role: keyof typeof AREAS, path: string) {
  server.reply("/api/v1/auth/refresh", { status: 200, body: { access_token: "t", expires_in: 3600 } });
  const me = { status: 200, body: { email: "me@co.example", role, areas: AREAS[role], two_step_on: true } };
  server.reply("/api/v1/staff/me", me, me);
  window.history.replaceState(null, "", path);
  render(<App routes={teamRoutes} />);
}

describe("metrics", () => {
  it("shows each number against the period before", async () => {
    server.reply(METRICS, metrics(false));
    openAs("product", "/metrics");
    const kpis = await screen.findAllByRole("button", { name: /Show the businesses/ });
    expect(kpis).toHaveLength(6);
    expect(kpis[0]).toHaveTextContent("Active businesses12Up 20% (was 10)");
    expect(kpis[1]).toHaveTextContent("New this period");
    expect(kpis[3]).toHaveTextContent("Down 30%");
    expect(screen.getByRole("img", { name: "Active businesses each day, highest 4" })).toBeInTheDocument();
  });

  it("sends the filters from the address and keeps changes there", async () => {
    server.reply(METRICS, metrics(false), metrics(false));
    openAs("product", "/metrics?group=gst&market=meesho&cohort=2026-12&compare=0&device=bogus");
    await screen.findAllByRole("button", { name: /Show the businesses/ });
    const url = new URL(server.sent.find((s) => s.path === METRICS)!.url);
    expect(url.searchParams.get("group")).toBe("gst");
    expect(url.searchParams.get("market")).toBe("meesho");
    expect(url.searchParams.get("cohort")).toBe("2026-12");
    expect(url.searchParams.get("compare")).toBe("false");
    expect(url.searchParams.get("device")).toBeNull();
    fireEvent.change(screen.getByLabelText("Opened Kartaa on"), { target: { value: "installed" } });
    await waitFor(() => expect(window.location.search).toContain("device=installed"));
  });

  it("opens the business list behind a number; product sees names but no email column", async () => {
    server.reply(METRICS, metrics(false));
    server.reply(LIST, list(null));
    openAs("product", "/metrics");
    fireEvent.click((await screen.findAllByRole("button", { name: /Show the businesses/ }))[2]);
    const dialog = await screen.findByRole("dialog", { name: "New businesses" });
    expect(await within(dialog).findByText("Vaashi Essentials")).toBeInTheDocument();
    expect(within(dialog).queryByText("Owner email")).toBeNull();
    expect(within(dialog).queryByRole("button", { name: "Copy emails for a service notice" })).toBeNull();
    expect(new URL(server.sent.find((s) => s.path === LIST)!.url).searchParams.get("metric")).toBe("new_businesses");
  });

  it("marketing sees emails, labelled for service notices only", async () => {
    server.reply(METRICS, metrics(true));
    server.reply(LIST, list("asha@example.com"));
    openAs("marketing", "/metrics");
    fireEvent.click((await screen.findAllByRole("button", { name: /Show the businesses/ }))[2]);
    const dialog = await screen.findByRole("dialog", { name: "New businesses" });
    expect(await within(dialog).findByText("asha@example.com")).toBeInTheDocument();
    expect(within(dialog).getByText(/Emails are for service notices/)).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Copy emails for a service notice" })).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: /Copy emails for tips and offers/ })).toBeNull(); // nobody here agreed
  });

  it("copies tips-and-offers emails only for people who agreed, apart from the service list", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    server.reply(METRICS, metrics(true));
    server.reply(LIST, list("asha@example.com", true));
    openAs("marketing", "/metrics?tab=segments&tips=yes");
    expect(await screen.findByText("Agreed to tips and offers")).toBeInTheDocument();
    expect(screen.getByText("At sign-up: 2 · In Settings: 1 · When asked inside Kartaa: 0")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Agreed to tips and offers").closest("button")!);
    const dialog = await screen.findByRole("dialog", { name: "Agreed to tips and offers" });
    fireEvent.click(await within(dialog).findByRole("button", { name: "Copy emails for tips and offers (1 agreed)" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith("asha@example.com"));
    fireEvent.click(within(dialog).getByRole("button", { name: "Copy emails for a service notice" }));
    await waitFor(() => expect(writeText).toHaveBeenLastCalledWith("asha@example.com, two@example.com"));
    const url = new URL(server.sent.find((s) => s.path === LIST)!.url);
    expect(url.searchParams.get("metric")).toBe("tips.agreed");
    expect(url.searchParams.get("tips")).toBe("yes");
  });

  it("shows the funnel and devices tabs from the same numbers", async () => {
    server.reply(METRICS, metrics(false));
    openAs("owner", "/metrics?tab=funnel");
    expect(await screen.findByText("Marked a return filed")).toBeInTheDocument();
    expect(screen.getByText("Prepared a return").closest("button")).toHaveTextContent("2 (20%, 50% of the step before)");
    fireEvent.click(screen.getByRole("tab", { name: "Devices" }));
    expect(await screen.findByRole("button", { name: /Phone browser/ })).toHaveTextContent("Phone browser6");
    expect(window.location.search).toContain("tab=devices");
  });
});

describe("the other dashboards", () => {
  it("shows feature use, retention, segments and where sign-ups come from", async () => {
    server.reply(METRICS, metrics(false));
    openAs("owner", "/metrics?tab=features");
    expect(await screen.findByRole("button", { name: /Uploaded GSTR-2B/ })).toHaveTextContent("2 (New this period)");
    fireEvent.click(screen.getByRole("tab", { name: "Retention" }));
    const table = await screen.findByRole("region", { name: "Retention by sign-up month" });
    expect(within(table).getByText("50%")).toHaveClass("heat-5");
    fireEvent.click(screen.getByRole("tab", { name: "Segments and at risk" }));
    expect(await screen.findByRole("button", { name: /Went quiet/ })).toHaveTextContent("4");
    fireEvent.click(screen.getByRole("tab", { name: "Where sign-ups come from" }));
    expect(await screen.findByText("google / cpc")).toBeInTheDocument();
    expect(screen.getByText("No other site (typed in, bookmark)")).toBeInTheDocument();
  });

  it("support sees only the Support tab, with dates and no customer filters", async () => {
    server.reply("/api/v1/staff/metrics/support", {
      status: 200,
      body: { period: { start: "2026-11-27", end: "2026-12-27" }, topics: [{ topic: "gst", label: "GST returns", opened: 3, closed: 1, open_now: 2, median_hours_to_reply: "4.5" }] },
    });
    openAs("support", "/metrics");
    expect(await screen.findByText("GST returns")).toBeInTheDocument();
    expect(screen.getAllByRole("tab").map((t) => t.textContent)).toEqual(["Support"]);
    expect(screen.queryByLabelText("Customer group")).toBeNull();
    expect(server.paths()).not.toContain(METRICS);
  });
});

describe("helpers", () => {
  it("describes a change", () => {
    expect(change(12, 10)).toBe("Up 20%");
    expect(change(0, 0)).toBe("No change");
    expect(change(3, 0)).toBe("New this period");
    expect(change(3, null)).toBeNull();
  });

  it("turns a preset range into 30 days ending tomorrow (India), and drops unknown filters", () => {
    const q = queryFrom(new URLSearchParams("market=ebay&cohort=bad"));
    expect((new Date(q.end as string).getTime() - new Date(q.start as string).getTime()) / 86400000).toBe(30);
    expect(q.market).toBeUndefined();
    expect(q.cohort).toBeUndefined();
    expect(q.compare).toBe(true);
  });
});
