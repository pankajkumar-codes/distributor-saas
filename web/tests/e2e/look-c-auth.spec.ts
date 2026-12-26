import { expect, test, type Page } from "@playwright/test";

import { agreeToTerms, codeFor } from "./helpers";

/** Look C on the signed-out screens (#685): the side panel, the rail, one laptop screen, and less motion on request. */

const LAPTOP = { width: 1366, height: 696 };

async function fitsOneScreen(page: Page, name: string) {
  const m = await page.evaluate(() => ({
    h: document.documentElement.scrollHeight - window.innerHeight,
    w: document.documentElement.scrollWidth - window.innerWidth,
  }));
  expect(m, `${name} fits 1366x696 with no scrolling`).toEqual({ h: 0, w: 0 });
}

test("every signed-out screen fits one laptop screen in Look C", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop-1280", "a laptop check; the phone layout scrolls by design");
  await page.setViewportSize(LAPTOP);
  const email = `lookc-${Date.now()}@example.com`;

  await page.goto("/signin");
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await expect(page.getByText("Welcome back to Kartaa.")).toBeVisible();
  await expect(page.getByText("Kartaa never asks for your GST portal password.")).toBeVisible();
  await expect(page.locator("h1")).toHaveCSS("font-family", /Fraunces/);
  await fitsOneScreen(page, "sign-in");
  await page.getByRole("button", { name: "Sign in" }).click();
  await fitsOneScreen(page, "sign-in with its errors");

  await page.goto("/reset");
  await expect(page.getByLabel(/email/i)).toBeVisible();
  await fitsOneScreen(page, "reset step 1");

  await page.goto("/signup");
  await expect(page.getByLabel("Email", { exact: true })).toBeVisible();
  await expect(page.locator(".auth-steps li")).toHaveCount(5);
  await expect(page.locator(".auth-steps li.now")).toContainText("Create your account");
  await expect(page.locator(".rules li")).toHaveCount(5);
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Password").fill("Seven-Lamps-42!");
  await agreeToTerms(page);
  await fitsOneScreen(page, "sign-up step 1");
  await page.getByRole("button", { name: "Email me a code" }).click();
  await expect(page.getByLabel("Digit 1 of 6")).toBeVisible();
  await expect(page.locator(".auth-steps li.now")).toContainText("Confirm your email");
  await fitsOneScreen(page, "sign-up step 2");

  await page.getByLabel("Digit 1 of 6").fill(await codeFor(email));
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Your business and GST" })).toBeVisible();
  await expect(page.locator(".auth-rail li.now")).toContainText("Step 3");
  await fitsOneScreen(page, "sign-up step 3");
  await page.getByLabel("GSTIN").fill("27AAPFU0939F1ZV");
  await page.getByLabel("Legal name (as on GST certificate)").fill("Look C Traders");
  await page.getByLabel("Address line 1").fill("12 Market Road");
  await page.getByLabel("City or town").fill("Pune");
  await page.getByLabel("PIN code").fill("411001");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByRole("heading", { name: "How you will use Kartaa" })).toBeVisible();
  await expect(page.locator(".auth-rail li.now")).toContainText("Step 4");
  await fitsOneScreen(page, "sign-up step 4");

  await page.getByRole("button", { name: "Sign out" }).click();
  await page.goto("/reset");
  await page.getByLabel(/email/i).fill(email);
  await page.getByRole("button", { name: /code/i }).first().click();
  await expect(page.getByLabel("New password")).toBeVisible();
  await expect(page.locator(".rules li")).toHaveCount(5);
  await fitsOneScreen(page, "reset step 2");
});

test("on a phone the welcome line sits above the form and the drawing under it (#803), and its dots stay still when less motion is asked for", async ({ page }, info) => {
  await page.emulateMedia({ reducedMotion: "no-preference" }); // the suite runs with reduced motion; this test starts with motion on
  await page.goto("/signin");
  await expect(page.getByRole("link", { name: "Kartaa home" })).toBeVisible();
  if (info.project.name === "phone-360") {
    await expect(page.getByText("Welcome back to Kartaa.")).toBeVisible();
    await expect(page.getByText("Kartaa never asks for your GST portal password.")).toBeVisible();
    const top = (el: Element) => el.getBoundingClientRect().top;
    const card = await page.locator(".auth-card").evaluate(top);
    expect(await page.locator(".auth-headline").evaluate(top)).toBeLessThan(card);
    expect(await page.locator(".auth-flow").evaluate(top)).toBeGreaterThan(card);
    await expect(page.getByRole("button", { name: "Sign in" })).toBeInViewport({ ratio: 1 }); // no scrolling to sign in
    const sideways = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(sideways).toBe(0);
    await page.setViewportSize({ width: 320, height: 568 }); // the narrowest phone: the drawing still fits
    const flow = await page.locator(".auth-flow").boundingBox();
    expect(flow!.x).toBeGreaterThanOrEqual(0);
    expect(flow!.x + flow!.width).toBeLessThanOrEqual(320);
    return;
  }
  await expect(page.locator(".auth-dot").first()).toHaveCSS("display", "block");
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(page.locator(".auth-dot").first()).toHaveCSS("display", "none");
  await expect(page.locator(".auth-card")).toHaveCSS("animation-name", "none");
});

test("the Kartaa logo on sign-in opens the front page, not sign-in again (#803)", async ({ page }) => {
  await page.goto("/signin");
  await page.getByRole("link", { name: "Kartaa home" }).click();
  await expect(page.getByRole("heading", { level: 1, name: /GST returns, invoices, or both/ })).toBeVisible();
  expect(new URL(page.url()).pathname).toBe("/");
});
