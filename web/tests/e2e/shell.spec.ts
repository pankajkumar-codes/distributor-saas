import { expect, test } from "@playwright/test";

import { createBusiness, noSeriousAxeFindings, signUp } from "./helpers";

// Mocks v16 app shell (#396): sidebar and top search on a laptop, bottom tab bar on a phone.
test("the v16 shell: sidebar and search on a laptop, tab bar on a phone", async ({ page }, info) => {
  await signUp(page, `e2e-shell-${info.project.name}-${Date.now()}@example.com`);
  await createBusiness(page);
  await noSeriousAxeFindings(page);

  if (info.project.name.startsWith("phone")) {
    const tabs = page.getByRole("navigation", { name: "Phone" });
    await expect(tabs).toBeVisible();
    await expect(page.getByRole("navigation", { name: "Main" })).toBeHidden();
    await expect(tabs.getByRole("link", { name: "Home" })).toHaveAttribute("aria-current", "page");
    await expect(page.getByRole("banner").getByRole("link", { name: /Kartaa/ })).toBeVisible();

    // More opens every screen of the sidebar (#802), and the phone's Back button closes it without leaving the page.
    const more = tabs.getByRole("button", { name: "More" });
    const menu = page.getByRole("navigation", { name: "All screens" });
    const home = page.url();
    await more.click();
    for (const name of ["Draft invoices", "Customers", "Products", "Purchase invoices", "Your GST filing", "Upload your reports", "Settings", "Help"])
      await expect(menu.getByRole("link", { name, exact: true })).toBeVisible();
    await expect(page.locator("main")).toBeHidden(); // covered, so not reachable by Tab or a screen reader either (#807)
    await noSeriousAxeFindings(page);
    await page.goBack();
    await expect(page.locator("main")).toBeVisible();
    await expect(menu).toBeHidden();
    await expect(more).toHaveAttribute("aria-expanded", "false");
    expect(page.url()).toBe(home);

    // Search is in the menu too; following a link closes it.
    await more.click();
    await menu.getByRole("combobox").fill("zzzz-none");
    await expect(menu.getByText(/Nothing matches/)).toBeVisible();
    await menu.getByRole("link", { name: "Customers", exact: true }).click();
    await expect(page).toHaveURL(/\/customers$/);
    await expect(menu).toBeHidden();
    await more.click();
    await menu.getByRole("link", { name: "Settings", exact: true }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Business setup" })).toBeVisible();

    // Home's tabs stay on one line, so Drafts never sits above the issued invoices.
    await tabs.getByRole("link", { name: "Home" }).click();
    const tops = await page.getByRole("tab").evaluateAll((els) => els.map((el) => Math.round(el.getBoundingClientRect().top)));
    expect(tops.length).toBe(3);
    expect(new Set(tops).size).toBe(1);
    expect(await page.getByRole("tablist").evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow).toBeLessThanOrEqual(0);
    return;
  }

  const nav = page.getByRole("navigation", { name: "Main" });
  await expect(nav).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Phone" })).toBeHidden();
  await expect(nav.locator("a[aria-current=page]")).toHaveText("Home");

  // Your GST filing: exactly one item is current, even though GSTR-1 and GSTR-3B may point here too.
  await nav.getByRole("link", { name: "Your GST filing" }).click();
  await expect(page).toHaveURL(/\/filing$/);
  await expect(nav.locator("a[aria-current=page]")).toHaveCount(1);
  await expect(nav.locator("a[aria-current=page]")).toHaveText("Your GST filing");

  // A child page marks its parent.
  await nav.getByRole("link", { name: "Settings" }).click();
  await page.getByRole("main").getByRole("link", { name: "Your team" }).click();
  await expect(nav.locator("a[aria-current=page]")).toHaveText("Settings");

  // Search suggests nothing until a letter is typed.
  const search = page.getByRole("combobox", { name: "Search invoices, customers and products" });
  await search.focus();
  await expect(page.getByRole("region", { name: "Customers" })).toHaveCount(0);
  await search.fill("zzzz-none");
  await expect(page.getByText(/Nothing matches/)).toBeVisible();

  // The sidebar itself never scrolls on the smallest laptop.
  await page.setViewportSize({ width: 1366, height: 696 });
  const sideOverflow = await page.locator("aside.side").evaluate((el) => el.scrollHeight - el.clientHeight);
  expect(sideOverflow).toBeLessThanOrEqual(0);
});
