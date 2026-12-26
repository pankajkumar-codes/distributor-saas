import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { fitLogo } from "../../src/screens/settings/logoImage";
import { LOGO_SHAPE_PROBLEM } from "../../src/screens/settings/pictureShape";
import { fakeApi } from "./fakeApi";

// jsdom has no canvas or image decoding: the redrawn picture is stood in for. The real one runs in the browser and the
// Android app.
const PICTURE = { image: "data:image/png;base64,iVBORw0KGgo=" };
const prepared = vi.hoisted(() => ({ next: null as null | { image: string; original?: string; notCleaned?: boolean } | { problem: string } }));
vi.mock("../../src/screens/settings/logoImage", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../src/screens/settings/logoImage")>()),
  logoFileToImage: async () => prepared.next ?? PICTURE,
}));

const REFRESH = "/api/v1/auth/refresh";
const ME = "/api/v1/me/businesses";
const LOGO = "/api/v1/b/b-1/logo";
const me = (role: string) => ({ status: 200, body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: "19ABCDE1234F1Z5", role }] } });
const saved = {
  content_type: "image/png", width: 600, height: 200, saved_at: "2026-12-07T20:00:00+05:30", image: "data:image/png;base64,iVBORw0KGgo=",
};
const lg = (available: boolean, logo: typeof saved | null = null) => ({ status: 200, body: { available, logo } });

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
});
afterEach(() => {
  prepared.next = null;
  vi.unstubAllGlobals();
});

function open(role = "owner", path = "/b/b-1/settings/logo") {
  server.reply(ME, me(role), me(role));
  window.history.replaceState(null, "", path);
  render(<App />);
}

describe("invoice logo", () => {
  it("fits a picture inside 720 x 360 without stretching or enlarging it", () => {
    expect(fitLogo(2000, 500)).toEqual({ width: 720, height: 180 });
    expect(fitLogo(1000, 1000)).toEqual({ width: 360, height: 360 });
    expect(fitLogo(200, 80)).toEqual({ width: 200, height: 80 });
  });

  it("is not found while the feature is switched off", async () => {
    server.reply(LOGO, lg(false));
    open();
    expect(await screen.findByText(/The link may be wrong/)).toBeInTheDocument();
  });

  it("lets an owner upload and save a logo, then shows it with Replace and Remove", async () => {
    server.reply(LOGO, lg(true));
    open();
    expect(await screen.findByRole("heading", { name: "Add your logo" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save logo" })).toBeDisabled(); // nothing chosen yet
    // A PNG header with its size (#738 reads it before drawing): 100 x 50 pixels.
    const head = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 0, 0, 13, 0x49, 0x48, 0x44, 0x52, 0, 0, 0, 100, 0, 0, 0, 50];
    const file = new File([new Uint8Array(head)], "logo.png", { type: "image/png" });
    fireEvent.change(screen.getByLabelText("Logo picture (PNG or JPG)"), { target: { files: [file] } });
    expect(await screen.findByAltText("The logo you chose")).toBeInTheDocument();
    server.reply(`PUT ${LOGO}`, lg(true, saved));
    fireEvent.click(screen.getByRole("button", { name: "Save logo" }));
    expect(await screen.findByAltText("Your saved logo")).toBeInTheDocument();
    const put = server.sent.find((s) => s.method === "PUT" && s.path === LOGO);
    expect(put?.body).toEqual({ image: "data:image/png;base64,iVBORw0KGgo=" });
    expect(screen.getByRole("button", { name: "Replace" })).toBeInTheDocument();

    server.reply(`DELETE ${LOGO}`, lg(true));
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, remove the logo" }));
    expect(await screen.findByRole("heading", { name: "Add your logo" })).toBeInTheDocument();
    expect(server.sent.some((s) => s.method === "DELETE" && s.path === LOGO)).toBe(true);
  });

  it("says why a portrait photo is refused and keeps Save disabled", async () => {  // #760
    prepared.next = { problem: LOGO_SHAPE_PROBLEM };
    server.reply(LOGO, lg(true));
    open();
    await screen.findByRole("heading", { name: "Add your logo" });
    const head = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 0, 0, 13, 0x49, 0x48, 0x44, 0x52, 0, 0, 0, 100, 0, 0, 0, 200];
    const file = new File([new Uint8Array(head)], "me.png", { type: "image/png" });
    fireEvent.change(screen.getByLabelText("Logo picture (PNG or JPG)"), { target: { files: [file] } });
    expect(await screen.findByText(LOGO_SHAPE_PROBLEM)).toBeInTheDocument();
    expect(screen.queryByAltText("The logo you chose")).toBeNull();
    expect(screen.getByRole("button", { name: "Save logo" })).toBeDisabled();
  });

  const choose = async () => {
    server.reply(LOGO, lg(true));
    open();
    await screen.findByRole("heading", { name: "Add your logo" });
    const head = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 0, 0, 13, 0x49, 0x48, 0x44, 0x52, 0, 0, 0, 100, 0, 0, 0, 50];
    fireEvent.change(screen.getByLabelText("Logo picture (PNG or JPG)"),
      { target: { files: [new File([new Uint8Array(head)], "logo.png", { type: "image/png" })] } });
  };
  const sent = () => server.sent.find((s) => s.method === "PUT" && s.path === LOGO)?.body;

  it("shows the logo without its background beside the original and saves the cleaned one", async () => {  // D-173
    prepared.next = { image: "data:image/png;base64,Y2xlYW4=", original: "data:image/png;base64,b3JpZw==" };
    await choose();
    expect(await screen.findByRole("radio", { name: /Background removed/ })).toBeChecked();
    expect(screen.getByAltText("Your logo as you uploaded it")).toBeInTheDocument();
    server.reply(`PUT ${LOGO}`, lg(true, saved));
    fireEvent.click(screen.getByRole("button", { name: "Save logo" }));
    await screen.findByAltText("Your saved logo");
    expect(sent()).toEqual({ image: "data:image/png;base64,Y2xlYW4=" });
  });

  it("saves the original when the person picks it", async () => {  // D-173
    prepared.next = { image: "data:image/png;base64,Y2xlYW4=", original: "data:image/png;base64,b3JpZw==" };
    await choose();
    fireEvent.click(await screen.findByRole("radio", { name: /Original/ }));
    server.reply(`PUT ${LOGO}`, lg(true, saved));
    fireEvent.click(screen.getByRole("button", { name: "Save logo" }));
    await screen.findByAltText("Your saved logo");
    expect(sent()).toEqual({ image: "data:image/png;base64,b3JpZw==" });
  });

  it("says when a logo's background was left in place", async () => {  // D-173
    prepared.next = { ...PICTURE, notCleaned: true };
    await choose();
    expect(await screen.findByText(/We didn't remove a background/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save logo" })).toBeEnabled();
  });

  it("shows the saved logo read-only to a role that can't change it", async () => {
    server.reply(LOGO, lg(true, saved));
    open("billing");
    expect(await screen.findByAltText("Your saved logo")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Replace" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Remove" })).toBeNull();
    expect(screen.getByText("Only an owner or admin can change the logo.")).toBeInTheDocument();
  });

  it("puts an Invoice logo link in Settings only while the feature is on", async () => {
    server.reply(LOGO, lg(true));
    open("owner", "/b/b-1/settings");
    expect(await screen.findByRole("link", { name: "Invoice logo" })).toHaveAttribute("href", "/b/b-1/settings/logo");
  });

  it("has no Invoice logo link in Settings while the feature is off", async () => {
    server.reply(LOGO, lg(false));
    open("owner", "/b/b-1/settings");
    expect(await screen.findByRole("link", { name: "Invoice numbering" })).toBeInTheDocument();
    await waitFor(() => expect(server.paths()).toContain(LOGO));
    expect(screen.queryByRole("link", { name: "Invoice logo" })).toBeNull();
  });
});
