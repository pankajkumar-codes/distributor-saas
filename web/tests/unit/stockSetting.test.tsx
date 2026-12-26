import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { fakeApi } from "./fakeApi";

// Settings > Stock (#800): off for every business until an owner or admin turns it on.
const PROFILE = "GET /api/v1/b/b-1/profile";
const PATCH = "PATCH /api/v1/b/b-1/profile";
const profile = (on: boolean, version = 4) => ({ business_id: "b-1", version, stock_tracking: on, stock_since: on ? "2026-12-25T10:00:00Z" : null });

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply("/api/v1/auth/refresh", { status: 200, body: { access_token: "t", expires_in: 3600 } });
});
afterEach(() => vi.unstubAllGlobals());

function open(role: string, path = "/b/b-1/settings/stock") {
  const mine = { status: 200, body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: "19ABCDE1234F1Z5", role }] } };
  server.reply("/api/v1/me/businesses", mine, mine, mine);
  window.history.replaceState(null, "", path);
  render(<App />);
}

describe("stock setting", () => {
  it("starts off, explains what on and off do, and an owner turns it on", async () => {
    server.reply(PROFILE, { status: 200, body: profile(false) });
    server.reply(PATCH, { status: 200, body: { profile: profile(true, 5), warnings: [] } });
    open("owner");
    expect(await screen.findByRole("radio", { name: "Don't track stock" })).toBeChecked();
    expect(screen.getByText(/counting starts afresh/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    fireEvent.click(screen.getByRole("radio", { name: "Track stock" }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, turn on stock" }));
    expect(await screen.findByText(/Saved\. Stock is on\. Open each product and enter its opening stock\./)).toBeInTheDocument();
    expect(screen.getByText(/Stock has been on since 25 Dec 2026/)).toBeInTheDocument();
    expect(server.sent.filter((s) => s.method === "PATCH").map((s) => s.body)).toEqual([{ stock_tracking: true }]);
    expect(server.sent.find((s) => s.method === "PATCH")!.headers.get("If-Match")).toBe("4");
  });

  it("shows the other members the choice without a way to change it", async () => {
    server.reply(PROFILE, { status: 200, body: profile(true) });
    open("accountant");
    expect(await screen.findByRole("heading", { name: "Track stock" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  });

  it("is a link on Settings, and the side menu has no Stock page any more", async () => {
    server.reply(PROFILE, { status: 200, body: profile(false) });
    open("owner", "/b/b-1/settings");
    expect(await screen.findByRole("link", { name: "Stock" })).toHaveAttribute("href", "/b/b-1/settings/stock");
    expect(screen.getAllByRole("link").map((a) => a.getAttribute("href"))).not.toContain("/b/b-1/stock");
  });
});
