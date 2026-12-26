import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { fakeApi } from "./fakeApi";

// Settings > Email reminders (#622): an owner turns GST due-date reminder emails off and back on for themselves.
const REFRESH = "/api/v1/auth/refresh";
const BUSINESSES = "/api/v1/me/businesses";
const ME = "GET /api/v1/me";
const SET = "PUT /api/v1/me/due-reminders";
const businesses = (role: string, due_reminders: boolean) => ({
  status: 200,
  body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: "19ABCDE1234F1Z5", role }], features: { due_reminders } },
});
const me = (due_reminders: boolean) => ({
  status: 200,
  body: { user: { id: "u-1", email: "asha@example.com", name: "Asha", totp_enabled: false, is_support: false, due_reminders }, memberships: [] },
});

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
});
afterEach(() => vi.unstubAllGlobals());

function open(role: string, switchOn: boolean, path = "/b/b-1/settings/reminders") {
  server.reply(BUSINESSES, businesses(role, switchOn), businesses(role, switchOn), businesses(role, switchOn));
  window.history.replaceState(null, "", path);
  render(<App />);
}

describe("email reminders setting", () => {
  it("is not found while the reminders switch is off", async () => {
    server.reply(ME, me(true));
    open("owner", false);
    expect(await screen.findByText(/The link may be wrong/)).toBeInTheDocument();
  });

  it("is not found for anyone but an owner, who are the only ones emailed", async () => {
    server.reply(ME, me(true));
    open("admin", true);
    expect(await screen.findByText(/The link may be wrong/)).toBeInTheDocument();
  });

  it("lets an owner turn reminder emails off, then back on", async () => {
    server.reply(ME, me(true), me(false), me(true));
    server.reply(SET, { status: 204 }, { status: 204 });
    open("owner", true);
    expect(await screen.findByRole("heading", { name: "On" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Turn off reminder emails" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, turn off reminders" }));
    expect(await screen.findByText(/Reminder emails are off/)).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Off" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Turn on reminder emails" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, turn on reminders" }));
    expect(await screen.findByText("Reminder emails are on.")).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "On" })).toBeInTheDocument();
    const puts = server.sent.filter((s) => s.method === "PUT" && s.path === "/api/v1/me/due-reminders");
    expect(puts.map((p) => p.body)).toEqual([{ on: false }, { on: true }]);
  });

  it("is linked from Business setup for owners only while the switch is on", async () => {
    server.reply(ME, me(true));
    open("owner", true, "/b/b-1/settings");
    expect(await screen.findByRole("link", { name: "Email reminders" })).toHaveAttribute("href", "/b/b-1/settings/reminders");
  });
});
