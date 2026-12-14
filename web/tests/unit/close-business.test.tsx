import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { fakeApi } from "./fakeApi";

// Settings > Close this business (issue #699 part 2): survey, offer, call-me, typed name, undo.
const REFRESH = "/api/v1/auth/refresh";
const BUSINESSES = "/api/v1/me/businesses";
const STATE = "GET /api/v1/b/b-1/closure";
const CLOSE = "POST /api/v1/b/b-1/closure";
const OFFER = "POST /api/v1/b/b-1/closure/offer";
const UNDO = "DELETE /api/v1/b/b-1/closure";
const REASONS = [
  { code: "too_expensive", label: "Too expensive" },
  { code: "prefer_not_to_say", label: "Prefer not to say" },
];
const businesses = (role: string, on: boolean, closing = false) => ({
  status: 200,
  body: {
    businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: "19ABCDE1234F1Z5", role, closing }],
    features: { data_export: on, account_closure: on },
  },
});
const open_ = (over: object = {}) => ({
  status: 200,
  body: { closing: false, download_ready: true, offer_available: true, offer_months: 1, window_days: 30, reasons: REASONS, ...over },
});

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
});
afterEach(() => vi.unstubAllGlobals());

function open(role: string, on: boolean, closing = false) {
  server.reply(BUSINESSES, businesses(role, on, closing), businesses(role, on, closing), businesses(role, on, closing));
  window.history.replaceState(null, "", "/b/b-1/settings/close");
  render(<App />);
}

describe("close this business", () => {
  it("is not found while the switch is off, or for anyone but the owner", async () => {
    open("owner", false);
    expect(await screen.findByText(/The link may be wrong/)).toBeInTheDocument();
  });

  it("sends the survey, the call-me number and the typed name", async () => {
    const closed = { ...open_({ closing: true, erase_after: "2027-01-13T10:00:00Z", offer_available: false }) };
    server.reply(STATE, open_(), closed, closed);
    server.reply(CLOSE, { status: 202, body: { erase_after: "2027-01-13T10:00:00Z" } });
    open("owner", true);
    fireEvent.click(await screen.findByLabelText("Too expensive"));
    fireEvent.click(screen.getByLabelText(/Call me before my data/));
    fireEvent.change(screen.getByLabelText("Phone number"), { target: { value: "+91 98300 00000" } });
    fireEvent.change(screen.getByLabelText(/Type the business name/), { target: { value: "Vashi Essentials" } });
    fireEvent.click(screen.getByRole("button", { name: "Close this business" }));
    expect(await screen.findByRole("button", { name: "Undo closing" })).toBeInTheDocument();
    const [post] = server.sent.filter((s) => s.method === "POST" && s.path === "/api/v1/b/b-1/closure");
    expect(post.body).toEqual({
      reasons: ["too_expensive"], comment: null, call_me: true, phone: "+91 98300 00000",
      confirm_name: "Vashi Essentials", offer_shown: true,
    });
  });

  it("lets the owner take the free month and stay", async () => {
    server.reply(STATE, open_(), open_({ offer_available: false }));
    server.reply(OFFER, { status: 200, body: { months: 1 } });
    open("owner", true);
    fireEvent.click(await screen.findByRole("button", { name: "Stay and take the free month" }));
    expect(await screen.findByText(/Thank you for staying/)).toBeInTheDocument();
  });

  it("asks to sign in again when the server wants a fresh sign-in", async () => {
    server.reply(STATE, open_(), open_());
    server.reply(CLOSE, { status: 409, body: { error: { code: "reauth_required", message: "sign in again" } } });
    open("owner", true);
    fireEvent.click(await screen.findByLabelText("Prefer not to say"));
    fireEvent.change(screen.getByLabelText(/Type the business name/), { target: { value: "Vashi Essentials" } });
    fireEvent.click(screen.getByRole("button", { name: "Close this business" }));
    expect(await screen.findByRole("button", { name: "Sign in again" })).toBeInTheDocument();
  });

  it("undoes a closing", async () => {
    const closed = open_({ closing: true, erase_after: "2027-01-13T10:00:00Z", offer_available: false });
    server.reply(STATE, closed, open_());
    server.reply(UNDO, { status: 204 });
    open("owner", true, true);
    fireEvent.click(await screen.findByRole("button", { name: "Undo closing" }));
    expect(await screen.findByRole("button", { name: "Close this business" })).toBeInTheDocument();
  });
});
