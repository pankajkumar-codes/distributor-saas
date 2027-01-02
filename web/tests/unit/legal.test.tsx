import { render, screen } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { OPERATOR, PRIVACY, TERMS, type Block, type LegalDoc } from "../../src/screens/legal/legalContent";
import { fakeApi } from "./fakeApi";

const SITE = JSON.parse(readFileSync(resolve(__dirname, "../../../landing/site.config.json"), "utf8"));

beforeEach(() => {
  resetSessionForTests();
  fakeApi(); // signed out: the refresh call answers 401 by default
});
afterEach(() => vi.unstubAllGlobals());

function open(path: string) {
  window.history.replaceState(null, "", path);
  render(<App />);
}
const words = (b: Block): string[] => (typeof b === "string" ? [b] : "list" in b ? b.list : b.pairs.flat());
const allText = (d: LegalDoc) => [...d.intro, ...d.sections.flatMap((s) => s.blocks)].flatMap(words).join("\n");

describe("the legal pages (#718)", () => {
  it("shows the privacy policy to a visitor, with who runs Kartaa, the Grievance Officer and a link to the terms", async () => {
    open("/privacy");
    expect(await screen.findByRole("heading", { level: 1, name: "Privacy policy" })).toBeInTheDocument();
    expect(screen.getByText(new RegExp(`Kartaa is operated by ${OPERATOR.name}, A92, Park 5`))).toBeInTheDocument();
    expect(screen.getByText(/Grievance Officer: Pankaj Kumar \(Founder\), support@kartaa\.co\.in/)).toBeInTheDocument();
    expect(screen.getByText(/Last updated: 1 January 2027/)).toBeInTheDocument();
    expect(screen.getByText(/bank account details you add are only printed on your invoices/)).toBeInTheDocument(); // #990
    expect(screen.getByText(/On day 30 we erase everything the business holds in Kartaa/)).toBeInTheDocument();
    expect(screen.getByText(/you can delete your own login from Settings/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Terms of use" })).toHaveAttribute("href", "/terms");
    expect(document.title).toMatch(/Privacy policy/);
  });

  it("shows the terms of use to a visitor, with the courts and the 30-day notices", async () => {
    open("/terms");
    expect(await screen.findByRole("heading", { level: 1, name: "Terms of use" })).toBeInTheDocument();
    expect(screen.getByText(/Courts at Sohna, Haryana have exclusive jurisdiction/)).toBeInTheDocument();
    expect(screen.getByText(/at least 30 days before paid plans start/)).toBeInTheDocument();
    expect(screen.getByText(/If we stop the service, we will give you at least 30 days' notice/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Privacy policy" })).toHaveAttribute("href", "/privacy");
  });

  it("has no unfilled marker, no price and no GST rate in either page", () => {
    for (const doc of [PRIVACY, TERMS]) {
      const text = allText(doc);
      expect(text).not.toMatch(/\[OPEN|\[BUILD|TODO|TBD|\*\*/);
      expect(text).not.toMatch(/Rs\s?\d{3}\b|\d{1,2}\s?%/); // prices and the GST rate wait for paid plans and GST registration
    }
    expect(allText(TERMS)).toMatch(/Rs 1,000/); // the liability floor is the one amount
  });

  it("names the same operator as the landing page's footer", () => {
    expect(SITE.legal_entity).toBe(OPERATOR.name);
    expect(SITE.privacy_url).toBe("/privacy");
    expect(SITE.terms_url).toBe("/terms");
  });

  it("links to both pages from sign-up and from the foot of the signed-out screens", async () => {
    open("/signup");
    // In a new tab, so what is typed on the form stays (#833).
    for (const [name, href] of [["Terms of use", "/terms"], ["Privacy policy", "/privacy"]]) {
      const link = await screen.findByRole("link", { name });
      expect(link).toHaveAttribute("href", href);
      expect(link).toHaveAttribute("target", "_blank");
    }
    expect(screen.getByRole("link", { name: "Privacy" })).toHaveAttribute("href", "/privacy");
    expect(screen.getByRole("link", { name: "Terms" })).toHaveAttribute("href", "/terms");
  });
});
