import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { placesText } from "../../src/screens/settings/changeTexts";
import { fakeApi } from "./fakeApi";

// Every on/off setting asks first (#811, D-185): it says what changes, and going back changes nothing.
const B = "/api/v1/b/b-1";
const ok = (body: unknown) => ({ status: 200, body });
const NONE = { amazon: false, flipkart: false, meesho: false, own_invoices: false };

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply("/api/v1/auth/refresh", ok({ access_token: "t", expires_in: 3600 }));
  server.reply("/api/v1/me/businesses", ok({ businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: "19ABCDE1234F1Z5", role: "owner" }], features: { due_reminders: true } }));
});
afterEach(() => vi.unstubAllGlobals());

const go = (path: string) => {
  window.history.replaceState(null, "", `/b/b-1/${path}`);
  render(<App />);
};
const me = (over: object) =>
  server.reply("/api/v1/me", ok({ user: { id: "u-1", email: "a@b.in", is_support: false, totp_enabled: false, ...over }, memberships: [] }));
const profile = (over: object) => server.reply(`GET ${B}/profile`, ok({ business_id: "b-1", version: 4, round_off_total: false, stock_tracking: false, stock_since: null, invoicing_enabled: true, ...over }));
const press = async (name: string) => {
  fireEvent.click(await screen.findByRole("button", { name }));
};
const pick = async (name: string) => {
  fireEvent.click(await screen.findByRole("radio", { name }));
};
const upi = (upi_id: string | null) => server.reply(`GET ${B}/payments/settings`, ok({ enabled: true, upi_id, upi_name: upi_id && "Vashi", version: 1 }));
const bank = (account_number: string | null) =>
  server.reply(`GET ${B}/payments/settings`, ok({ enabled: true, upi_id: null, upi_name: null, version: 0, bank_accounts: account_number ? [{ position: 1, account_name: "Vashi", account_number, ifsc: "ABCD0123456", bank_name: "Test Bank", branch: null, account_type: null, version: 1 }] : [] }));
const PICTURE = { image: "data:image/png;base64,iVBORw0KGgo=", saved_at: "2026-12-01T08:00:00Z" };
const grant = { id: "g-1", given_at: "2026-10-24T08:50:00Z", expires_at: "2099-10-25T08:50:00Z", given_by: { user_id: "u-1", name: "A" }, reason: null, status: "active", ended_at: null, ended_by: null, pages_viewed: 0, sections: ["customers"] };

type Case = { name: string; path: string; ready: () => void; ask: () => Promise<void>; title: string; says: RegExp };
const saveAfter = (label: string) => async () => {
  await pick(label);
  await press("Save");
};
const CASES: Case[] = [
  { name: "round off on", path: "settings/round-off", ready: () => profile({}), ask: saveAfter("Round to the nearest rupee"), title: "Round invoice totals to the nearest rupee?", says: /from now on will be rounded/ },
  { name: "round off off", path: "settings/round-off", ready: () => profile({ round_off_total: true }), ask: saveAfter("Keep exact paise"), title: "Stop rounding invoice totals?", says: /from now on won't be rounded/ },
  { name: "invoicing off", path: "settings/invoicing", ready: () => profile({}), ask: saveAfter("Don't make invoices in Kartaa"), title: "Turn off invoicing?", says: /still count in this month's GST/ },
  {
    name: "invoicing off with drafts", path: "settings/invoicing", title: "Turn off invoicing?", says: /You have 2 unfinished now/, ask: saveAfter("Don't make invoices in Kartaa"),
    ready: () => {
      profile({});
      server.reply(`GET ${B}/drafts`, ok({ items: [{ id: "x-1" }, { id: "x-2" }], has_more: false, next_cursor: null }));
    },
  },
  { name: "invoicing on", path: "settings/invoicing", ready: () => profile({ invoicing_enabled: false }), ask: saveAfter("Make invoices in Kartaa"), title: "Turn on invoicing?", says: /numbers carry on from where they stopped/ },
  { name: "stock on", path: "settings/stock", ready: () => profile({}), ask: saveAfter("Track stock"), title: "Turn on stock?", says: /opening stock/ },
  { name: "stock off", path: "settings/stock", ready: () => profile({ stock_tracking: true, stock_since: "2026-12-01T08:00:00Z" }), ask: saveAfter("Don't track stock"), title: "Turn off stock?", says: /the count starts afresh/ },
  { name: "reminders on", path: "settings/reminders", ready: () => me({ due_reminders: false }), ask: () => press("Turn on reminder emails"), title: "Turn on reminder emails?", says: /3 days before/ },
  { name: "reminders off", path: "settings/reminders", ready: () => me({ due_reminders: true }), ask: () => press("Turn off reminder emails"), title: "Turn off reminder emails?", says: /We won't email you/ },
  { name: "tips on", path: "settings/tips", ready: () => me({ tips: false }), ask: () => press("Turn on tips and offers"), title: "Turn on tips and offers?", says: /You can stop them here at any time/ },
  { name: "tips off", path: "settings/tips", ready: () => me({ tips: true }), ask: () => press("Turn off tips and offers"), title: "Turn off tips and offers?", says: /reminders and other emails about your account don't depend on this/ },
  { name: "two-step on", path: "settings/security", ready: () => me({}), ask: () => press("Turn on two-step sign-in"), title: "Turn on two-step sign-in?", says: /6-digit code/ },
  { name: "live numbering", path: "settings/numbering", ready: () => server.reply(`GET ${B}/numbering`, ok({ live: false, live_available: true, scope: "gstin_kind_month", max_prefix_length: 3, series: [{ kind: "invoice", label: "Invoice", prefix: "INV", first_number: 1, width: 6, issued_in_app: true }] })), ask: () => press("Turn on live numbering"), title: "Turn on live numbering?", says: /This can't be turned off again/ },
  { name: "support access given", path: "settings/support", ready: () => server.reply(`${B}/support-grants`, ok({ grants: [] })), ask: async () => { fireEvent.click(await screen.findByRole("checkbox", { name: "Customers" })); await press("Give support read-only access"); }, title: "Let our support team view your business?", says: /can't change anything/ },
  { name: "support access ended", path: "settings/support", ready: () => server.reply(`${B}/support-grants`, ok({ grants: [grant] })), ask: () => press("End access now"), title: "End support access now?", says: /from their next request/ },
  {
    name: "payment QR code on", path: "settings/payments", ready: () => upi(null), title: "Print a payment QR code on your invoices?", says: /pay shop@okhdfc \(Vashi\)/,
    ask: async () => {
      fireEvent.change(await screen.findByRole("textbox", { name: "Your UPI ID" }), { target: { value: "shop@okhdfc" } });
      fireEvent.change(screen.getByRole("textbox", { name: "Name the buyer sees when paying" }), { target: { value: "Vashi" } });
      await press("Save UPI details");
    },
  },
  {
    name: "payment QR code off", path: "settings/payments", ready: () => upi("shop@okhdfc"), title: "Stop printing the payment QR code?", says: /keep their QR code/,
    ask: async () => {
      const id = await screen.findByRole("textbox", { name: "Your UPI ID" });
      await waitFor(() => expect(id).toHaveValue("shop@okhdfc"));
      fireEvent.change(id, { target: { value: "" } });
      await press("Save UPI details");
    },
  },
  {
    name: "bank details saved", path: "settings/payments", ready: () => bank(null), title: "Print these bank details on your invoices?", says: /Kartaa can't check that it is yours/,
    ask: async () => {
      for (const [name, value] of Object.entries({ "Account name": "Vashi", "Account number": "001234567890", IFSC: "ABCD0123456", "Bank name": "Test Bank" }))
        fireEvent.change(await screen.findByRole("textbox", { name }), { target: { value } });
      await press("Save bank details");
    },
  },
  { name: "bank details removed", path: "settings/payments", ready: () => bank("001234567890"), ask: () => press("Remove bank details"), title: "Remove your bank details?", says: /keep their bank details/ },
  { name: "logo removed", path: "settings/logo", ready: () => server.reply(`${B}/logo`, ok({ available: true, logo: PICTURE })), ask: () => press("Remove"), title: "Remove your logo?", says: /print without your logo/ },
  { name: "signature removed", path: "settings/signature", ready: () => server.reply(`${B}/signature`, ok({ available: true, signature: PICTURE })), ask: () => press("Remove"), title: "Remove your signature?", says: /blank for a hand signature/ },
  {
    name: "a marketplace unticked", path: "onboarding/marketplaces", ready: () => server.reply(`${B}/channels`, ok({ ...NONE, amazon: true, meesho: true, answered: true })), title: "Turn off Meesho?", says: /still count/,
    ask: async () => {
      await waitFor(() => expect(screen.getByRole("checkbox", { name: "Meesho" })).toBeChecked());
      fireEvent.click(screen.getByRole("checkbox", { name: "Meesho" }));
      await press("Save where you sell");
    },
  },
];

describe("the pop-up before an on/off setting changes", () => {
  it.each(CASES)("$name: says what changes, and going back sends nothing", async ({ path, ready, ask, title, says }) => {
    ready();
    go(path);
    await ask();
    const box = screen.getByRole("dialog", { name: title });
    expect(within(box).getAllByText(says).length).toBeGreaterThan(0);
    const back = within(box).getByRole("button", { name: "Go back" });
    expect(back).toHaveFocus(); // Enter on a pop-up nobody read changes nothing
    fireEvent.click(back);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(server.sent.filter((s) => s.method !== "GET" && s.path.startsWith("/api/v1/") && !s.path.includes("/auth/"))).toEqual([]);
  });

  it("closes on Escape, the × and a click outside without sending anything", async () => {
    profile({});
    go("settings/round-off");
    await pick("Round to the nearest rupee");
    const closers = [
      (d: HTMLElement) => fireEvent.keyDown(d, { key: "Escape" }),
      (d: HTMLElement) => fireEvent.click(within(d).getByRole("button", { name: "Close" })),
      (d: HTMLElement) => fireEvent.mouseDown(d.parentElement!),
    ];
    for (const close of closers) {
      await press("Save");
      close(screen.getByRole("dialog"));
      expect(screen.queryByRole("dialog")).toBeNull();
    }
    expect(screen.getByRole("radio", { name: "Round to the nearest rupee" })).toBeChecked(); // the choice waits for them
    expect(server.sent.some((s) => s.method === "PATCH")).toBe(false);
  });

  it("keeps Tab inside the pop-up, both ways round", async () => {
    profile({});
    go("settings/round-off");
    await saveAfter("Round to the nearest rupee")();
    const box = screen.getByRole("dialog");
    const buttons = within(box).getAllByRole("button");
    buttons.at(-1)!.focus();
    fireEvent.keyDown(document.activeElement!, { key: "Tab" });
    expect(buttons[0]).toHaveFocus();
    fireEvent.keyDown(document.activeElement!, { key: "Tab", shiftKey: true });
    expect(buttons.at(-1)).toHaveFocus();
  });

  it("changes the UPI ID without asking: the QR code was on and stays on", async () => {
    upi("shop@okhdfc");
    server.reply(`PUT ${B}/payments/settings`, ok({ enabled: true, upi_id: "new@okicici", upi_name: "Vashi", version: 2 }));
    go("settings/payments");
    const id = await screen.findByRole("textbox", { name: "Your UPI ID" });
    await waitFor(() => expect(id).toHaveValue("shop@okhdfc"));
    fireEvent.change(id, { target: { value: "new@okicici" } });
    await press("Save UPI details");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
  });

  it("names every place added and removed in one save", () => {
    const t = placesText({ ...NONE, amazon: true }, { ...NONE, flipkart: true, meesho: true, own_invoices: true });
    const words = JSON.stringify(t);
    expect(t.title).toBe("Change where you sell?");
    expect(words).toContain("a place for Flipkart, Meesho and Invoices made elsewhere");
    expect(words).toContain("the Flipkart and Meesho files"); // own invoices are never asked for
    expect(words).toContain("no longer has a place for Amazon");
    expect(t.warning).toContain("If you sold on Amazon");
  });
});
