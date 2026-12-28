import { fireEvent, render, screen, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { FEATURES_OFF, type Features } from "../../src/auth/useFeatures";
import { FILING_STEPS, HELP_GROUPS, visibleGroups } from "../../src/screens/help/helpContent";
import { supportContact } from "../../src/support";
import { fakeApi } from "./fakeApi";

const REFRESH = "/api/v1/auth/refresh";
const ME = "/api/v1/me/businesses";
const membership = { business_id: "b-1", display_name: "Vashi Essentials", gstin: null, role: "owner" };
const me = (features: Partial<Features> = {}) => ({ status: 200, body: { businesses: [membership], is_support: false, features: { ...FEATURES_OFF, ...features } } });

// The value the build reads (vite.config.ts); tests follow it, so filling it in doesn't break them.
const SITE_SUPPORT: string = JSON.parse(readFileSync(resolve(__dirname, "../../../landing/site.config.json"), "utf8")).support_contact;

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
});
afterEach(() => vi.unstubAllGlobals());

function open(path: string) {
  window.history.replaceState(null, "", path);
  render(<App />);
}
function signedIn(features: Partial<Features> = {}) {
  server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
  server.reply(ME, me(features), me(features), me(features));
}
const questions = () => screen.getAllByRole("group").map((d) => d.querySelector("summary")?.textContent);
const ALL_ON: Features = Object.fromEntries(Object.keys(FEATURES_OFF).map((k) => [k, true])) as Features;

describe("the Help link", () => {
  it("is in the top bar of a signed-in screen and opens the business's Help page", async () => {
    signedIn();
    open("/b/b-1/settings/audit");
    const link = await screen.findByRole("link", { name: "Help" });
    expect(link).toHaveAttribute("href", "/b/b-1/help");
    fireEvent.click(link);
    expect(await screen.findByRole("heading", { level: 1, name: "Help" })).toBeInTheDocument();
    expect(document.title).toBe("Help · Kartaa");
  });

  it("is under the sign-in card, and opens Help without signing in", async () => {
    open("/signin");
    const link = await screen.findByRole("link", { name: "Help" });
    expect(link).toHaveAttribute("href", "/help");
    fireEvent.click(link);
    expect(await screen.findByRole("heading", { level: 1, name: "Help" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "How filing day works" })).toBeInTheDocument();
    // Signed out there is no business to link into, and the footer doesn't link the page to itself.
    expect(screen.queryByRole("link", { name: /^Open / })).toBeNull();
    expect(screen.queryByRole("link", { name: "Help" })).toBeNull();
    expect(screen.getByRole("link", { name: "Back to Kartaa" })).toHaveAttribute("href", "/");
  });
});

describe("the Help page", () => {
  it("walks through filing day in order, with links to the screens it names", async () => {
    signedIn();
    open("/b/b-1/help");
    const steps = within(await screen.findByRole("region", { name: "How filing day works" })).getAllByRole("listitem");
    expect(steps.map((li) => li.querySelector("b")?.textContent)).toEqual(FILING_STEPS.map((s) => s.title));
    expect(screen.getByText(/Uploading does not file the return: only you can file it/)).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Open Your GST filing" })[0]).toHaveAttribute("href", "/b/b-1/filing");
    expect(screen.getAllByRole("link", { name: "Open Upload your reports" })[0]).toHaveAttribute("href", "/b/b-1/uploads");
  });

  it("while every switch is off: says Amazon can't go into a return and invoices are practice ones, and hides the rest", async () => {
    signedIn();
    open("/b/b-1/help");
    await screen.findByRole("region", { name: "Common questions" });
    const shown = questions();
    expect(shown).toContain("Why can't my Amazon report go into my return?");
    expect(shown).toContain("What is a practice invoice?");
    for (const hidden of [
      "How do I start making real invoices?",
      "How do I record a payment or remind a customer?",
      "Can I add my signature to invoices?",
      "Can Kartaa read a photo of a purchase bill?",
      "How do I check my purchase bills against GSTR-2B?",
      "I look after several businesses. Can I see them all at once?",
    ]) {
      expect(shown).not.toContain(hidden);
    }
    // The reverse-charge e-invoice answer (#721) needs no switch, so Purchases stays with only that answer.
    expect(shown).toContain("I buy from suppliers without a GSTIN and pay tax under reverse charge. Does that need an e-invoice?");
  });

  it("shows a switched-on feature's answer, and drops the answers it makes untrue", async () => {
    signedIn(ALL_ON);
    open("/b/b-1/help");
    await screen.findByRole("region", { name: "Common questions" });
    const shown = questions();
    expect(shown).toContain("How do I record a payment or remind a customer?");
    expect(shown).toContain("How do I check my purchase bills against GSTR-2B?");
    expect(shown).toContain("Can I add my signature to invoices?");
    expect(shown).toContain("Can Kartaa read a photo of a purchase bill?");
    expect(shown).toContain("I look after several businesses. Can I see them all at once?");
    expect(shown).toContain("How do I start making real invoices?");
    expect(shown).not.toContain("What is a practice invoice?");
    expect(shown).not.toContain("Why can't my Amazon report go into my return?");
  });

  it("counts a switch the server doesn't send as off", async () => {
    server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
    server.reply(ME, { status: 200, body: { businesses: [membership], is_support: false, features: { client_workspace: false } } });
    open("/b/b-1/help");
    await screen.findByRole("region", { name: "Common questions" });
    expect(questions()).not.toContain("How do I record a payment or remind a customer?");
    expect(questions()).toContain("What is a practice invoice?");
  });

  it("has a support section with the landing page's support contact", async () => {
    signedIn();
    open("/b/b-1/help");
    const contact = await screen.findByRole("region", { name: "Contact support" });
    const c = supportContact(SITE_SUPPORT);
    if (c.kind === "unset") expect(within(contact).getByText(/The support address is not set yet/)).toBeInTheDocument();
    else if (c.kind === "email") expect(within(contact).getByRole("link", { name: c.address })).toHaveAttribute("href", `mailto:${c.address}`);
    else if (c.kind === "link") expect(within(contact).getByRole("link", { name: "Contact support" })).toHaveAttribute("href", c.href);
    else expect(within(contact).getByText(c.text)).toBeInTheDocument();
  });
});

describe("visibleGroups", () => {
  it("keeps every answer with no switch, whatever the switches", () => {
    const always = HELP_GROUPS.flatMap((g) => g.answers).filter((a) => !a.show).map((a) => a.id);
    for (const f of [FEATURES_OFF, ALL_ON]) {
      const ids = visibleGroups(f).flatMap((g) => g.answers.map((a) => a.id));
      for (const id of always) expect(ids).toContain(id);
    }
  });

  it("tells sellers on Shopify and other platforms to use the own invoices template, and never claims TCS sales", () => {
    const answer = HELP_GROUPS.flatMap((g) => g.answers).find((a) => a.id === "other-platforms");
    expect(answer).toBeDefined();
    expect(answer!.show).toBeUndefined();
    const text = answer!.a.join(" ");
    expect(text).toMatch(/own invoices Excel template/);
    expect(text).toMatch(/Shopify/);
    expect(text).toMatch(/can't read its report yet/);
    expect(answer!.link?.to).toBe("/uploads");
  });

  it("says how long records and security logs are kept (#697)", () => {
    const answer = HELP_GROUPS.flatMap((g) => g.answers).find((a) => a.id === "data-kept-how-long");
    expect(answer?.show).toBeUndefined();
    expect(answer?.a.join(" ")).toContain("for as long as your account is open");
    expect(answer?.a.join(" ")).toContain("security logs for one year");
    expect(answer?.a.join(" ")).toContain("deleted two years after you upload them");
    expect(answer?.a.join(" ")).toContain("Keep your own copy");
  });

  it("says GSTR-3B sales tax is fixed through GSTR-1A and the Tax Liability Breakup is saved before filing (#912)", () => {
    const step = FILING_STEPS.find((s) => s.title === "Do your GSTR-3B");
    expect(step?.text).toMatch(/correct it through GSTR-1A before you file GSTR-3B/);
    expect(step?.text).toMatch(/save the Tax Liability Breakup/);
  });

  it("gives every answer a unique id", () => {
    const ids = HELP_GROUPS.flatMap((g) => g.answers.map((a) => a.id));
    expect(new Set(ids).size).toBe(ids.length);
  });
});

describe("supportContact", () => {
  it.each([
    ["TODO: support address to confirm", { kind: "unset" }],
    ["", { kind: "unset" }],
    ["  todo later ", { kind: "unset" }],
    ["help@kartaa.co.in", { kind: "email", address: "help@kartaa.co.in" }],
    ["https://kartaa.co.in/support", { kind: "link", href: "https://kartaa.co.in/support" }],
    ["javascript:alert(1)", { kind: "text", text: "javascript:alert(1)" }],
    ["Call 1800 000 0000, 10 am to 6 pm", { kind: "text", text: "Call 1800 000 0000, 10 am to 6 pm" }],
  ])("reads %j", (value, want) => {
    expect(supportContact(value)).toEqual(want);
  });

  it("is the landing page's value when called with none", () => {
    expect(supportContact()).toEqual(supportContact(SITE_SUPPORT));
  });
});
