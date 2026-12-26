import { expect, test } from "@playwright/test";

import { noSeriousAxeFindings, signUp } from "./helpers";

// http://localhost:5173/ is the Kartaa landing page for a visitor with no session; its buttons lead into the app.
test("/ shows the landing page; Sign in and Sign up lead to /signin and /signup", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/localhost:5173\/$/);
  await expect(page.getByRole("heading", { level: 1, name: /GST returns, invoices, or both\. Use only what you need/ })).toBeVisible();
  // Look C (#685): the page's own script and its three fonts load from the landing build, and nothing is blocked or missing.
  expect((await page.request.get("/site.js")).headers()["content-type"]).toContain("javascript");
  await expect.poll(() => page.evaluate(() => document.fonts.check('16px "Fraunces Variable"'))).toBe(true);
  await expect(page.locator("html")).toHaveClass(/\bjs\b/);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);

  await page.getByRole("link", { name: "Sign in" }).first().click();
  await expect(page).toHaveURL(/\/signin$/);
  await expect(page.getByRole("heading", { name: /sign in/i })).toBeVisible();

  await page.goto("/");
  await page.getByRole("link", { name: "Sign up" }).first().click();
  await expect(page).toHaveURL(/\/signup$/);

  // Three equal ways to start, each a sign-up with that choice already picked (#816).
  for (const [name, start] of [["Start with GST returns", "gst"], ["Start with invoices", "invoices"], ["Start with both", "both"]]) {
    await page.goto("/");
    await page.getByRole("link", { name, exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/signup\\?start=${start}$`));
    await expect(page.getByText("Pick what you need. Change it any time.")).toBeVisible();
  }

  // The free marketplace summary (#624) is a sign-up that remembers where the seller came from.
  await page.goto("/");
  await page.getByRole("link", { name: "Get my free summary" }).click();
  await expect(page).toHaveURL(/\/signup\?start=marketplace$/);
  await expect(page.getByLabel("Email", { exact: true })).toBeVisible();
});

test("a signed-in person at / goes to the app, and the landing page is back after sign-out", async ({ page }, info) => {
  await signUp(page, `e2e-landing-${info.project.name}-${Date.now()}@example.com`);
  await page.goto("/");
  await expect(page).toHaveURL(/\/(onboarding\/business|b\/[^/]+\/home|businesses)$/);
  await expect(page.getByRole("heading", { level: 1, name: /GST returns, invoices, or both\. Use only what you need/ })).toHaveCount(0);

  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/signin$/);
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1, name: /GST returns, invoices, or both\. Use only what you need/ })).toBeVisible();
});

// Look C (#685). The demo shows one step at a time and a click picks a step; "Pause motion" stops every moving part
// (WCAG 2.2.2), and a device that asks for less motion gets a still page with nothing missing.
test("the three-step demo, the pause control and reduced motion", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "no-preference" }); // the suite runs with reduced motion; this test starts with motion on
  await page.goto("/");
  const tabs = page.locator(".demo-tab");
  await expect(tabs).toHaveCount(3);
  await expect(page.locator("#demo-1")).toBeVisible();
  await expect(page.locator("#demo-3")).toBeHidden();
  await tabs.nth(2).click();
  await expect(tabs.nth(2)).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator("#demo-3")).toBeVisible();
  await expect(page.locator("#demo-1")).toBeHidden();

  // Either box pauses everything, and the two boxes stay in step.
  await page.locator("#demo [data-pause]").check();
  await expect(page.locator("#scene [data-pause]")).toBeChecked();
  const running = await page.evaluate(() =>
    [...document.querySelectorAll(".mo")].filter((el) => getComputedStyle(el).animationName !== "none" && getComputedStyle(el).animationPlayState !== "paused").length,
  );
  expect(running).toBe(0);

  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.reload();
  const moving = await page.evaluate(() => [...document.querySelectorAll("*")].filter((el) => getComputedStyle(el).animationName !== "none").length);
  expect(moving).toBe(0);
  // Every heading and the hero's words are there without any animation having run.
  for (const text of ["GST for small businesses in India", "Three things Kartaa can do for you", "Built so you can check everything", "Before you sign up"]) {
    const el = page.getByText(text, { exact: true });
    await el.scrollIntoViewIfNeeded();
    await expect(el).toBeVisible();
    expect(await el.evaluate((node) => getComputedStyle(node).opacity)).toBe("1");
  }
  await expect(page.locator("[data-pause]").first()).toBeHidden(); // nothing left to pause
});

// The page claims only what is switched on in production: no prices, no GST rate, and the issuing wording because
// landing/site.config.json says invoice_issuing is "on" (D-154; the build check refuses that wording while it is "off").
test("the landing page states no price and no rate, and says invoices are issued", async ({ page }) => {
  await page.goto("/");
  const text = await page.locator("body").innerText();
  expect(text).not.toMatch(/₹\s?\d{3,}\s*(per|a)\s*(month|quarter)/i);
  expect(text).not.toMatch(/\b18\s?%/);
  expect(text).toMatch(/then issue the invoice\./);
  // Numbers and GSTR-1 are promised only for live numbering, which each owner turns on (practice is the default).
  expect(text).toMatch(/You start with practice invoices/);
  expect(text).toMatch(/After you turn on live numbering, each issued invoice gets its own number/);
  expect(text).not.toMatch(/Each issued invoice gets its own number|Issued invoices go into your sales return|Issued, counted in GSTR-1/);
  expect(text).not.toMatch(/opens soon|Invoices open soon|not switched on yet|ready to upload/i);
  // Contrast is measured on the still page (the suite runs with reduced motion): while a part fades in, its colour is briefly between two values.
  await noSeriousAxeFindings(page);
});
