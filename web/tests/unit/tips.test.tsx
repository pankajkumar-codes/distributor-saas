import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { fakeApi } from "./fakeApi";

// Settings > Tips and offers (#833): each member's own choice, in any role.
const SET = "PUT /api/v1/me/tips";
const me = (tips: boolean) => ({
  status: 200,
  body: { user: { id: "u-1", email: "asha@example.com", name: "Asha", totp_enabled: false, is_support: false, tips }, memberships: [] },
});
let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply("/api/v1/auth/refresh", { status: 200, body: { access_token: "t", expires_in: 3600 } });
});
afterEach(() => vi.unstubAllGlobals());

function open(role: string) {
  server.reply("/api/v1/me/businesses", { status: 200, body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: null, role }] } });
  window.history.replaceState(null, "", "/b/b-1/settings/tips");
  render(<App />);
}

it.each(["owner", "billing", "ca"])("lets a member in the role %s turn tips and offers on, then off", async (role) => {
  server.reply("GET /api/v1/me", me(false), me(true), me(false));
  server.reply(SET, { status: 204 }, { status: 204 });
  open(role);
  expect(await screen.findByRole("heading", { name: "Off" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Turn on tips and offers" }));
  fireEvent.click(screen.getByRole("button", { name: "Yes, email me" }));
  expect(await screen.findByText("Tips and offers are on.")).toBeInTheDocument();
  fireEvent.click(await screen.findByRole("button", { name: "Turn off tips and offers" }));
  fireEvent.click(screen.getByRole("button", { name: "Yes, turn off" }));
  expect(await screen.findByText("Tips and offers are off.")).toBeInTheDocument();
  expect(server.sent.filter((s) => s.path === "/api/v1/me/tips").map((s) => s.body)).toEqual([{ on: true }, { on: false }]);
});

it("says so when the change is refused, and shows what is still true", async () => {
  server.reply("GET /api/v1/me", me(false), me(false));
  server.reply(SET, { status: 500, body: "" });
  open("owner");
  fireEvent.click(await screen.findByRole("button", { name: "Turn on tips and offers" }));
  fireEvent.click(screen.getByRole("button", { name: "Yes, email me" }));
  expect(await screen.findByText(/Something went wrong on our side/)).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Off" })).toBeInTheDocument();
});
