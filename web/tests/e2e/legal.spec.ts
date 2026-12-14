import { expect, test } from "@playwright/test";

import { noSeriousAxeFindings } from "./helpers";

// #718: the privacy policy and the terms are public pages; sign-up and the landing page's footer link to them.
test("a visitor can read the privacy policy and the terms, and reach them from sign-up and the landing page", async ({ page }) => {
  await page.goto("/signup");
  await page.getByRole("link", { name: "Terms of use" }).click();
  await expect(page).toHaveURL(/\/terms$/);
  await expect(page.getByRole("heading", { level: 1, name: "Terms of use" })).toBeVisible();
  await expect(page.getByText(/Courts at Sohna, Haryana have exclusive jurisdiction/)).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
  await noSeriousAxeFindings(page);

  await page.getByRole("link", { name: "Privacy policy" }).click();
  await expect(page).toHaveURL(/\/privacy$/);
  await expect(page.getByRole("heading", { level: 1, name: "Privacy policy" })).toBeVisible();
  await expect(page.getByText(/Kartaa is operated by 3YP Solutions/)).toBeVisible();
  await expect(page.getByText(/On day 30 we erase everything the business holds in Kartaa/)).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
  await noSeriousAxeFindings(page);

  await page.goto("/");
  await page.getByRole("contentinfo").getByRole("link", { name: "Privacy policy" }).click();
  await expect(page).toHaveURL(/\/privacy$/);
  await expect(page.getByRole("heading", { level: 1, name: "Privacy policy" })).toBeVisible();
});
