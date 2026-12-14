import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { fakeApi } from "./fakeApi";

// Settings > Delete my login (issue #699 part 4): team members only, typed email, fresh sign-in, then signed out.
const REFRESH = "/api/v1/auth/refresh";
const BUSINESSES = "/api/v1/me/businesses";
const DELETE = "POST /api/v1/me/delete-login";
const businesses = (role: string, on: boolean) => ({
  status: 200,
  body: {
    businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: "19ABCDE1234F1Z5", role, closing: false }],
    features: { data_export: on, account_closure: on },
  },
});

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
  server.reply("POST /api/v1/auth/signout", { status: 204 });
});
afterEach(() => vi.unstubAllGlobals());

function open(role: string, on: boolean) {
  server.reply(BUSINESSES, businesses(role, on), businesses(role, on), businesses(role, on));
  window.history.replaceState(null, "", "/b/b-1/settings/delete-login");
  render(<App />);
}

describe("delete my login", () => {
  it("is not found while the switch is off", async () => {
    open("admin", false);
    expect(await screen.findByText(/The link may be wrong/)).toBeInTheDocument();
  });

  it("tells an owner to close the business first", async () => {
    open("owner", true);
    expect(await screen.findByText(/You own a business on Kartaa/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete my login" })).not.toBeInTheDocument();
  });

  it("sends the typed email, then signs out to the sign-in page", async () => {
    server.reply(DELETE, { status: 204 });
    open("billing", true);
    fireEvent.change(await screen.findByLabelText("Type the email you sign in with"), { target: { value: " asha@example.com " } });
    fireEvent.click(screen.getByRole("button", { name: "Delete my login" }));
    await waitFor(() => expect(screen.getByText(/emailed you to confirm it/)).toBeInTheDocument());
    expect(window.location.pathname).toBe("/signin");
    const [post] = server.sent.filter((s) => s.method === "POST" && s.path === "/api/v1/me/delete-login");
    expect(post.body).toEqual({ confirm_email: "asha@example.com" });
  });

  it("says when the email doesn't match, and asks for a fresh sign-in", async () => {
    server.reply(
      DELETE,
      { status: 422, body: { error: { code: "email_mismatch", message: "type your email" } } },
      { status: 409, body: { error: { code: "reauth_required", message: "sign in again" } } },
    );
    open("ca", true);
    fireEvent.change(await screen.findByLabelText("Type the email you sign in with"), { target: { value: "x@example.com" } });
    fireEvent.click(screen.getByRole("button", { name: "Delete my login" }));
    expect(await screen.findByText("That isn't the email you sign in with.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Delete my login" }));
    expect(await screen.findByRole("button", { name: "Sign in again" })).toBeInTheDocument();
  });

  it("is not sent with an empty email", async () => {
    open("admin", true);
    fireEvent.click(await screen.findByRole("button", { name: "Delete my login" }));
    expect(await screen.findByText("Type the email you sign in with.")).toBeInTheDocument();
    expect(server.sent.some((s) => s.path === "/api/v1/me/delete-login")).toBe(false);
  });
});
