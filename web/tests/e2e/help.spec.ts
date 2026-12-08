import { expect, test } from "@playwright/test";

import { createBusiness, noSeriousAxeFindings, signUp } from "./helpers";

// Help inside the app (#615): one link in the top bar of every signed-in screen, the same page on a laptop and a phone
// (and so in the Android app, which is this web build), and a link under the signed-out card.
test("Help is one press away on every screen, at both sizes", async ({ page }, info) => {
  await page.goto("/signin");
  await page.getByRole("link", { name: "Help" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Help" })).toBeVisible();
  await expect(page.getByRole("heading", { level: 2, name: "How filing day works" })).toBeVisible();

  await signUp(page, `e2e-help-${info.project.name}-${Date.now()}@example.com`);
  await createBusiness(page);
  for (const where of ["filing", "uploads", "settings"]) {
    await page.goto(page.url().replace(/\/b\/([^/]+)\/.*$/, `/b/$1/${where}`));
    await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
    await expect(page.getByRole("banner").getByRole("link", { name: "Help" })).toBeVisible();
  }
  await page.getByRole("banner").getByRole("link", { name: "Help" }).click();
  await expect(page).toHaveURL(/\/b\/[^/]+\/help$/);
  await expect(page.getByRole("heading", { level: 1, name: "Help" })).toBeVisible();

  // The shipped switches: Amazon is on (#630), so its "can't" entry is gone; switched-off features are not mentioned.
  await expect(page.getByText("Why can't my Amazon report go into my return?")).toHaveCount(0);
  await expect(page.getByText("How do I record a payment or remind a customer?")).toHaveCount(0);
  await page.getByText("Does Kartaa file my return for me?").click();
  await expect(page.getByText(/You upload it and file the return on the GST portal yourself/)).toBeVisible();

  // An answer's link opens the screen it names.
  await page.getByRole("link", { name: "Open Your GST filing" }).first().click();
  await expect(page).toHaveURL(/\/filing$/);
  await page.goBack();

  await noSeriousAxeFindings(page);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});
