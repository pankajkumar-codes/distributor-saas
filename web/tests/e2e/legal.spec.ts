import { expect, test } from "@playwright/test";

import { noSeriousAxeFindings } from "./helpers";

// #718: the privacy policy and the terms are public pages; sign-up and the landing page's footer link to them.
test("a visitor can read the privacy policy and the terms, and reach them from sign-up and the landing page", async ({ page }) => {
  // The links open a new tab: the box isn't ticked by them, and what is typed on the form stays (#833).
  await page.goto("/signup");
  await page.getByLabel("Email", { exact: true }).fill("asha@example.com");
  for (const [name, at] of [["Terms of use", /\/terms$/], ["Privacy policy", /\/privacy$/]] as const) {
    const [tab] = await Promise.all([page.waitForEvent("popup"), page.getByRole("link", { name, exact: true }).click()]);
    await expect(tab).toHaveURL(at);
    await expect(tab.getByRole("heading", { level: 1, name })).toBeVisible();
    await tab.close();
  }
  for (const box of await page.getByRole("checkbox").all()) await expect(box).not.toBeChecked();
  await expect(page.getByLabel("Email", { exact: true })).toHaveValue("asha@example.com");

  await page.goto("/terms");
  await expect(page).toHaveURL(/\/terms$/);
  await expect(page.getByRole("heading", { level: 1, name: "Terms of use" })).toBeVisible();
  await expect(page.getByText(/Courts at Sohna, Haryana have exclusive jurisdiction/)).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
  await noSeriousAxeFindings(page);

  await page.getByRole("link", { name: "Privacy policy" }).click();
  await expect(page).toHaveURL(/\/privacy$/);
  await expect(page.getByRole("heading", { level: 1, name: "Privacy policy" })).toBeVisible();
  await expect(page.getByText(/Kartaa is operated by 3YP Labs/)).toBeVisible();
  await expect(page.getByText(/On day 30 we erase everything the business holds in Kartaa/)).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
  await noSeriousAxeFindings(page);

  await page.goto("/");
  await page.getByRole("contentinfo").getByRole("link", { name: "Privacy policy" }).click();
  await expect(page).toHaveURL(/\/privacy$/);
  await expect(page.getByRole("heading", { level: 1, name: "Privacy policy" })).toBeVisible();
});
