import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { routes } from "../../src/routes";
import { teamRoutes } from "../../src/team/routes";
import { fakeApi } from "./fakeApi";

vi.mock("../../src/site", () => ({ TEAM_SITE: true }));

// The company's own area (D-187): its own sign-in, first-time setup, and the pages each role opens.
const REFRESH = "/api/v1/auth/refresh";
const STAFF = "/api/v1/staff/me";
const AREAS = { owner: ["support", "numbers", "emails", "team"], support: ["support"], marketing: ["numbers", "emails"], product: ["numbers"] };
const me = (role: keyof typeof AREAS, two_step_on = true) => ({ status: 200, body: { email: "me@co.example", role, areas: AREAS[role], two_step_on } });
const refused = (status: number, code: string, extra = {}) => ({ status, body: { error: { code, message: code, ...extra } } });

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
});
afterEach(() => vi.unstubAllGlobals());

function open(path: string) {
  window.history.replaceState(null, "", path);
  render(<App routes={teamRoutes} />);
}
function openAs(role: keyof typeof AREAS, path: string) {
  server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
  server.reply(STAFF, me(role), me(role));
  open(path);
}
const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

describe("signing in and setting up", () => {
  it("offers setup instead of sign-up, and none of the public site's text", async () => {
    open("/signin");
    expect(await screen.findByRole("link", { name: "Set up your account" })).toHaveAttribute("href", "/setup");
    expect(screen.queryByText("Create an account")).toBeNull();
    expect(screen.queryByText(/Your data stays in India/)).toBeNull();
  });

  it("has no sign-up page", async () => {
    open("/signup");
    expect(await screen.findByRole("heading", { name: "We couldn't find that page" })).toBeInTheDocument();
  });

  it("sets a password with the emailed code, then asks for two-step sign-in", async () => {
    server.reply("/api/v1/auth/signup", { status: 202, body: { code_ttl_minutes: 10, code_max_tries: 5 } });
    server.reply("/api/v1/auth/signup/verify", { status: 200, body: { access_token: "t", expires_in: 3600 } });
    server.reply(STAFF, me("owner", false));
    open("/setup");
    await screen.findByRole("heading", { name: "Set up your account" });
    type("Work email", " me@co.example ");
    type("Choose a password", "Seven-Lamps-42!");
    fireEvent.click(screen.getByRole("button", { name: "Send code" }));
    await screen.findByRole("heading", { name: "Check your email" });
    expect(screen.getByText(/has been added, we sent it a code/)).toBeInTheDocument();
    fireEvent.change(screen.getAllByRole("textbox")[0], { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByRole("heading", { name: "Turn on two-step sign-in first" })).toBeInTheDocument();
    expect(server.sent.find((s) => s.path.endsWith("/verify"))!.body).toEqual({ email: "me@co.example", code: "123456", password: "Seven-Lamps-42!" });
  });
});

describe("what each role opens", () => {
  it.each([
    ["owner", ["Requests", "Support", "Metrics", "Customers", "Team"], "/requests"],
    ["support", ["Requests", "Support", "Metrics"], "/requests"],
    ["marketing", ["Metrics", "Customers"], "/metrics"],
    ["product", ["Metrics", "Customers"], "/metrics"],
  ] as const)("%s", async (role, names, first) => {
    openAs(role, "/");
    await waitFor(() => expect(window.location.pathname).toBe(first));
    const nav = await screen.findByRole("navigation", { name: "Main" });
    await waitFor(() => expect(within(nav).getAllByRole("link").map((a) => a.textContent)).toEqual(names));
  });

  it("says so on a page outside the role, and asks the server for nothing there", async () => {
    openAs("product", "/people");
    expect(await screen.findByRole("heading", { name: "Your role doesn't include this page" })).toBeInTheDocument();
    expect(server.paths()).not.toContain("/api/v1/staff/team");
  });

  it("is not found for a customer's account", async () => {
    server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
    server.reply(STAFF, refused(404, "not_found"));
    open("/customers");
    expect(await screen.findByRole("heading", { name: "We couldn't find that page" })).toBeInTheDocument();
  });

  it("keeps every internal page out of the customers' app", () => {
    const paths = routes.map((r) => r.path);
    for (const p of ["/requests", "/requests/:requestId", "/support", "/support/totp-recovery", "/customers", "/people", "/setup"]) expect(paths).not.toContain(p);
  });
});

describe("Support", () => {
  const grant = { grant_id: "g-1", business_id: "b-1", business_name: "Vashi Essentials", expires_at: "2099-10-25T08:50:00Z", given_at: "2099-10-24T08:50:00Z", given_by: "asha@shop.example", reason: "Return looks wrong" };

  it("lists the businesses with who gave access, why, and when it ends", async () => {
    server.reply("/api/v1/support/grants", { status: 200, body: { grants: [{ ...grant, sections: ["customers", "returns"] }] } });
    openAs("support", "/support");
    const item = (await screen.findByRole("link", { name: "Vashi Essentials" })).closest("li")!;
    expect(item).toHaveTextContent("access ends 25-Oct-2099, 14:20");
    expect(item).toHaveTextContent("by asha@shop.example. Reason: Return looks wrong");
    expect(item).toHaveTextContent("Shared with you: Customers and GST filing");
  });

  it("says so when no business has given access", async () => {
    server.reply("/api/v1/support/grants", { status: 200, body: { grants: [] } });
    openAs("support", "/support");
    expect(await screen.findByText("No business has given support access right now.")).toBeInTheDocument();
  });
});

describe("support removes someone's two-step sign-in (LLD-2 §6.3)", () => {
  const RECOVER = "/api/v1/support/totp-recovery";
  const RECOVER_CONFIRM = "/api/v1/support/totp-recovery/confirm";
  const enter = (code: string) => fireEvent.paste(screen.getByLabelText("Digit 1 of 6"), { clipboardData: { getData: () => code } });
  const posts = (path: string) => server.sent.filter((s) => s.path === path && s.method === "POST");

  it("emails the account a code, then takes the code the person reads out", async () => {
    server.reply(RECOVER, { status: 202, body: { code_ttl_minutes: 10, code_max_tries: 5 } });
    server.reply(RECOVER_CONFIRM, refused(400, "code_not_accepted"), { status: 204 });
    openAs("support", "/support/totp-recovery");
    fireEvent.click(await screen.findByRole("button", { name: "Email them a code" }));
    expect(screen.getByText("Enter the account's email.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Their account email"), { target: { value: " lost@phone.example " } });
    fireEvent.click(screen.getByRole("button", { name: "Email them a code" }));
    // The same words whether or not the account exists (the server's reply is uniform too).
    expect(await screen.findByText(/If lost@phone\.example has two-step sign-in on/)).toHaveTextContent("10 minutes and 5 tries");
    enter("123456");
    fireEvent.click(screen.getByRole("button", { name: "Remove two-step sign-in" }));
    expect(await screen.findByText(/That code didn't work/)).toBeInTheDocument();
    enter("654321");
    fireEvent.click(screen.getByRole("button", { name: "Remove two-step sign-in" }));
    expect(await screen.findByText(/Two-step sign-in is off for lost@phone\.example/)).toBeInTheDocument();
    expect(posts(RECOVER).map((s) => s.body)).toEqual([{ email: "lost@phone.example" }]);
    expect(posts(RECOVER_CONFIRM).map((s) => s.body)).toEqual([
      { email: "lost@phone.example", code: "123456" },
      { email: "lost@phone.example", code: "654321" },
    ]);
  });
});

describe("Customers", () => {
  const numbers = (can_see_emails: boolean) => ({
    status: 200,
    body: {
      businesses: 3,
      owners: 2,
      people: 5,
      kinds: [
        { kind: "both", businesses: 1, people: 1 },
        { kind: "invoices", businesses: 2, people: 2 },
        { kind: "gst", businesses: 4, people: 4 },
        { kind: "no_business", businesses: 0, people: 1 },
      ],
      new_businesses: [{ month: "2026-12", businesses: 3 }],
      can_see_emails,
    },
  });

  it("shows the counts, and no emails to product", async () => {
    server.reply("/api/v1/staff/customers", numbers(false));
    openAs("product", "/customers");
    const use = await screen.findByRole("region", { name: "By what they use" });
    expect(within(use).getByText("Invoices only").closest("li")).toHaveTextContent(/2$/);
    expect(within(use).getByText("GST returns only").closest("li")).toHaveTextContent(/4$/);
    expect(within(use).getByText("Setup not finished").closest("li")).toHaveTextContent(/0$/);
    expect(screen.getByText("December 2026")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Email addresses" })).toBeNull();
  });

  it("shows how customers open Kartaa, by way and by kind of device, with the overlap", async () => {
    server.reply("/api/v1/staff/customers", numbers(false));
    server.reply("/api/v1/staff/usage", {
      status: 200,
      body: {
        months: [
          {
            month: "2026-12",
            people: 3,
            channels: [
              { bucket: "phone_browser", people: 2 },
              { bucket: "installed", people: 1 },
              { bucket: "computer_browser", people: 1 },
            ],
            devices: [
              { bucket: "android", people: 2 },
              { bucket: "windows", people: 1 },
            ],
            ways: [
              { bucket: "1", people: 2 },
              { bucket: "2+", people: 1 },
            ],
          },
        ],
      },
    });
    openAs("product", "/customers");
    const ways = await screen.findByRole("region", { name: "How they opened it" });
    const cells = (region: HTMLElement) => within(within(region).getByRole("row", { name: /Dec 2026/ })).getAllByRole("cell").map((c) => c.textContent);
    // People, computer browser, phone browser, installed app, Android app, used 2 or more ways
    expect(cells(ways)).toEqual(["3", "1", "2", "1", "0", "1"]);
    // People, Android, iPhone or iPad, Windows, Mac, Other
    expect(cells(screen.getByRole("region", { name: "Kind of device" }))).toEqual(["3", "2", "0", "1", "0", "0"]);
    expect(screen.getByText(/can add up to more than People/)).toBeInTheDocument();
  });

  it("says when there are no usage counts yet", async () => {
    server.reply("/api/v1/staff/customers", numbers(false));
    server.reply("/api/v1/staff/usage", { status: 200, body: { months: [] } });
    openAs("product", "/customers");
    expect(await screen.findByText(/No counts yet/)).toBeInTheDocument();
  });

  it("asks for a list of emails only when told to, for the group chosen", async () => {
    server.reply("/api/v1/staff/customers", numbers(true));
    server.reply("/api/v1/staff/customers/emails", { status: 200, body: { emails: ["a@x.example", "b@x.example"] } });
    openAs("marketing", "/customers");
    await screen.findByRole("heading", { name: "Email addresses" });
    expect(server.paths()).not.toContain("/api/v1/staff/customers/emails");
    fireEvent.change(screen.getByLabelText("Which customers"), { target: { value: "invoices" } });
    fireEvent.click(screen.getByRole("button", { name: "Show the emails" }));
    expect(await screen.findByLabelText("2 addresses")).toHaveValue("a@x.example, b@x.example");
    expect(server.sent.find((s) => s.path.endsWith("/emails"))!.url).toContain("kind=invoices");
  });
});

describe("Team", () => {
  const TEAM = "/api/v1/staff/team";
  const INVITES = "/api/v1/staff/team/invites";
  const person = (email: string, over = {}) => ({ id: email.split("@")[0], email, role: "support", joined: true, me: false, two_step_on: true, invite_expires_at: null, invite_expired: false, ...over });
  const team = (...people: object[]) => ({ status: 200, body: { people: [person("me@co.example", { role: "owner", me: true }), ...people] } });

  it("shows the owner a customer's email clearly refused", async () => {
    server.reply(TEAM, team());
    const text = "This email is already enrolled as a customer. Enter a different email for this person.";
    server.reply(INVITES, { status: 409, body: { error: { code: "already_customer", message: text, fix: text, field: "email" } } });
    openAs("owner", "/people");
    await screen.findByText("me@co.example");
    type("Work email", "asha@shop.example");
    fireEvent.change(screen.getByLabelText("Role"), { target: { value: "marketing" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(await screen.findByText(text)).toBeInTheDocument();
    expect(screen.getByLabelText("Work email")).toHaveValue("asha@shop.example");
    expect(server.sent.find((s) => s.path === INVITES)!.body).toEqual({ email: "asha@shop.example", role: "marketing" });
  });

  it("adds a person and shows them as invited", async () => {
    const waiting = person("new@co.example", { joined: false, two_step_on: false, invite_expires_at: "2099-01-01T00:00:00Z" });
    server.reply(TEAM, team(), team(waiting));
    server.reply(INVITES, { status: 201, body: { id: "i-1", email: "new@co.example", role: "support", expires_at: "2099-01-01T00:00:00Z" } });
    openAs("owner", "/people");
    await screen.findByText("me@co.example");
    type("Work email", "new@co.example");
    fireEvent.change(screen.getByLabelText("Role"), { target: { value: "support" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(await screen.findByText(/new@co.example is added as Support/)).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Cancel invitation" })).toBeInTheDocument();
  });

  it("changes a role, and removes only after a yes", async () => {
    const asha = person("asha@co.example");
    server.reply(TEAM, team(asha), team({ ...asha, role: "product" }), team());
    server.reply(`PATCH ${TEAM}/people/asha`, { status: 204 });
    server.reply(`DELETE ${TEAM}/people/asha`, { status: 204 });
    openAs("owner", "/people");
    fireEvent.change(await screen.findByLabelText("Role of asha@co.example"), { target: { value: "product" } });
    expect(await screen.findByText("asha@co.example is now Product.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    expect(server.sent.some((s) => s.method === "DELETE")).toBe(false);
    fireEvent.click(within(screen.getByRole("group", { name: "Confirm for asha@co.example" })).getByRole("button", { name: "Remove" }));
    expect(await screen.findByText("asha@co.example no longer has access.")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByLabelText("Role of asha@co.example")).toBeNull());
  });
});
