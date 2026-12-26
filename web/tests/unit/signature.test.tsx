import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { dataUrlBytes, fitSize } from "../../src/screens/settings/signatureImage";
import { fakeApi } from "./fakeApi";

// jsdom has no canvas: the drawn picture is stood in for. The real conversion runs in the browser and the Android app.
vi.mock("../../src/screens/settings/signatureImage", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../src/screens/settings/signatureImage")>()),
  prepareSignature: () => ({ image: "data:image/png;base64,iVBORw0KGgo=" }),
}));

const REFRESH = "/api/v1/auth/refresh";
const ME = "/api/v1/me/businesses";
const SIGNATURE = "/api/v1/b/b-1/signature";
const me = (role: string) => ({ status: 200, body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: "19ABCDE1234F1Z5", role }] } });
const saved = {
  content_type: "image/png", width: 600, height: 200, saved_at: "2026-12-06T20:00:00+05:30", image: "data:image/png;base64,iVBORw0KGgo=",
};
const sig = (available: boolean, signature: typeof saved | null = null) => ({ status: 200, body: { available, signature } });

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
});
afterEach(() => vi.unstubAllGlobals());

function open(role = "owner", path = "/b/b-1/settings/signature") {
  server.reply(ME, me(role), me(role));
  window.history.replaceState(null, "", path);
  render(<App />);
}

describe("invoice signature", () => {
  it("fits a picture inside 600 x 200 without stretching or enlarging it, and counts data URL bytes", () => {
    expect(fitSize(1200, 300)).toEqual({ width: 600, height: 150 });
    expect(fitSize(300, 400)).toEqual({ width: 150, height: 200 });
    expect(fitSize(120, 40)).toEqual({ width: 120, height: 40 });
    expect(dataUrlBytes("data:image/png;base64,AAAA")).toBe(3);
    expect(dataUrlBytes("data:image/png;base64,AA==")).toBe(1);
  });

  it("is not found while the feature is switched off", async () => {
    server.reply(SIGNATURE, sig(false));
    open();
    expect(await screen.findByText(/The link may be wrong/)).toBeInTheDocument();
  });

  it("lets an owner draw and save a signature, then shows it with Replace and Remove", async () => {
    server.reply(SIGNATURE, sig(true));
    open();
    expect(await screen.findByRole("heading", { name: "Add a signature" })).toBeInTheDocument();
    // #710: the screen says what the picture is not, and what happens without one.
    expect(screen.getByText(/the space stays blank for a hand signature\. It is a picture of your signature, not a digital signature\./)).toBeInTheDocument();
    const save = screen.getByRole("button", { name: "Save signature" });
    expect(save).toBeDisabled(); // nothing drawn yet
    const pad = screen.getByLabelText(/Signature pad/);
    const ctx = { beginPath: vi.fn(), moveTo: vi.fn(), lineTo: vi.fn(), stroke: vi.fn() };
    (pad as HTMLCanvasElement).getContext = (() => ctx) as unknown as HTMLCanvasElement["getContext"];
    fireEvent.pointerDown(pad, { clientX: 10, clientY: 10, pointerId: 1 });
    fireEvent.pointerMove(pad, { clientX: 40, clientY: 20, pointerId: 1 });
    fireEvent.pointerUp(pad, { pointerId: 1 });
    expect(ctx.stroke).toHaveBeenCalled();
    server.reply(`PUT ${SIGNATURE}`, sig(true, saved));
    fireEvent.click(screen.getByRole("button", { name: "Save signature" }));
    expect(await screen.findByAltText("Your saved signature")).toBeInTheDocument();
    const put = server.sent.find((s) => s.method === "PUT" && s.path === SIGNATURE);
    expect(put?.body).toEqual({ image: "data:image/png;base64,iVBORw0KGgo=" });
    expect(screen.getByRole("button", { name: "Replace" })).toBeInTheDocument();

    server.reply(`DELETE ${SIGNATURE}`, sig(true));
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, remove the signature" }));
    expect(await screen.findByRole("heading", { name: "Add a signature" })).toBeInTheDocument();
    expect(server.sent.some((s) => s.method === "DELETE" && s.path === SIGNATURE)).toBe(true);
  });

  it("shows the saved signature read-only to a role that can't change it", async () => {
    server.reply(SIGNATURE, sig(true, saved));
    open("billing");
    expect(await screen.findByAltText("Your saved signature")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Replace" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Remove" })).toBeNull();
    expect(screen.getByText("Only an owner or admin can change the signature.")).toBeInTheDocument();
  });

  it("puts an Invoice signature link in Settings only while the feature is on", async () => {
    server.reply(SIGNATURE, sig(true));
    open("owner", "/b/b-1/settings");
    expect(await screen.findByRole("link", { name: "Invoice signature" })).toHaveAttribute("href", "/b/b-1/settings/signature");
  });

  it("has no Invoice signature link in Settings while the feature is off", async () => {
    server.reply(SIGNATURE, sig(false));
    open("owner", "/b/b-1/settings");
    expect(await screen.findByRole("link", { name: "Invoice numbering" })).toBeInTheDocument();
    await waitFor(() => expect(server.paths()).toContain(SIGNATURE));
    expect(screen.queryByRole("link", { name: "Invoice signature" })).toBeNull();
  });
});
