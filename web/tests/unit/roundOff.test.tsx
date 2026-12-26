import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { fakeApi } from "./fakeApi";

// Settings > Round off (#780, D-174): exact paise until an owner or admin chooses the nearest rupee.
const PROFILE = "GET /api/v1/b/b-1/profile";
const PATCH = "PATCH /api/v1/b/b-1/profile";
const profile = (round_off_total: boolean, version = 4) => ({ business_id: "b-1", version, round_off_total });

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply("/api/v1/auth/refresh", { status: 200, body: { access_token: "t", expires_in: 3600 } });
});
afterEach(() => vi.unstubAllGlobals());

function open(role: string) {
  const mine = { status: 200, body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: "19ABCDE1234F1Z5", role }] } };
  server.reply("/api/v1/me/businesses", mine, mine, mine);
  window.history.replaceState(null, "", "/b/b-1/settings/round-off");
  render(<App />);
}

describe("round off setting", () => {
  it("starts on exact paise, and an owner turns rounding on", async () => {
    server.reply(PROFILE, { status: 200, body: profile(false) });
    server.reply(PATCH, { status: 200, body: { profile: profile(true, 5), warnings: [] } });
    open("owner");
    expect(await screen.findByRole("radio", { name: "Keep exact paise" })).toBeChecked();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    fireEvent.click(screen.getByRole("radio", { name: "Round to the nearest rupee" }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, round totals" }));
    expect(await screen.findByText("Saved. New invoices round to the nearest rupee.")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Round to the nearest rupee" })).toBeChecked();
    const sent = server.sent.filter((s) => s.method === "PATCH");
    expect(sent.map((s) => s.body)).toEqual([{ round_off_total: true }]);
  });

  it("keeps the choice and reloads when someone else changed the business first", async () => {
    server.reply(PROFILE, { status: 200, body: profile(false) }, { status: 200, body: profile(false, 5) });
    server.reply(PATCH, { status: 409, body: { error: { code: "stale_record", message: "Someone changed this" } } });
    open("admin");
    fireEvent.click(await screen.findByRole("radio", { name: "Round to the nearest rupee" }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, round totals" }));
    expect(await screen.findByText(/Press Save again/)).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Round to the nearest rupee" })).toBeChecked();
    await vi.waitFor(() => expect(server.sent.filter((s) => s.method === "GET" && s.path.endsWith("/profile"))).toHaveLength(2));
  });

  it("shows the other members the choice without a way to change it", async () => {
    server.reply(PROFILE, { status: 200, body: profile(true) });
    open("accountant");
    expect(await screen.findByRole("heading", { name: "Round to the nearest rupee" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  });
});
