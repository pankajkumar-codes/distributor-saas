import { expect, test } from "@playwright/test";

import { createBusiness, noSeriousAxeFindings, signUp } from "./helpers";

// A business that only prepares returns turns invoicing off, and on again (#814, D-186), on a laptop and on a phone.
test("invoicing can be turned off and on again, and New invoice says why it doesn't work", async ({ page }, info) => {
  test.setTimeout(90_000);
  await signUp(page, `e2e-inv-off-${info.project.name}-${Date.now()}@example.com`);
  await createBusiness(page);
  const b = page.url().match(/\/b\/[0-9a-f-]{36}/)![0];
  await expect(page.getByText("Add your first product")).not.toHaveCount(0);

  await page.goto(`${b}/settings/invoicing`);
  await page.getByRole("radio", { name: "Don't make invoices in Kartaa" }).check();
  await page.getByRole("button", { name: "Save" }).click();
  await page.getByRole("button", { name: "Yes, turn off invoicing" }).click();
  await expect(page.getByText("Saved. Invoicing is off.")).toBeVisible();

  // Home no longer asks for a product or a customer.
  await page.goto(`${b}/home`);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByText("Add your first product")).toHaveCount(0);

  const off = page.locator("button.is-off:visible").first();
  await expect(off).toHaveAttribute("aria-disabled", "true");
  await noSeriousAxeFindings(page);
  await info.attach("home", { body: await page.screenshot(), contentType: "image/png" });
  if (info.project.name.startsWith("phone")) {
    await page.getByRole("button", { name: "More" }).click();
    const menu = page.getByRole("navigation", { name: "All screens" });
    for (const name of ["Issued invoices", "Customers", "Products"]) await expect(menu.getByRole("link", { name })).toHaveCount(0); // nothing in them yet
    await expect(menu.getByRole("link", { name: "Purchase invoices" })).toBeVisible();
    await info.attach("menu", { body: await page.screenshot(), contentType: "image/png" });
    await menu.getByRole("button", { name: "New invoice" }).click({ force: true }); // aria-disabled: Playwright would wait for it
  } else {
    await off.click({ force: true });
  }
  const box = page.getByRole("dialog", { name: "Invoicing is off" });
  await expect(box).toBeInViewport({ ratio: 1 });
  await info.attach("message", { body: await page.screenshot(), contentType: "image/png" });
  await box.getByRole("link", { name: "Turn it on" }).click();

  await page.getByRole("radio", { name: "Make invoices in Kartaa", exact: true }).check();
  await page.getByRole("button", { name: "Save" }).click();
  await page.getByRole("button", { name: "Yes, turn on invoicing" }).click();
  await expect(page.getByText("Saved. Invoicing is on.")).toBeVisible();
  await expect(page.locator(".is-off")).toHaveCount(0);
  await page.goto(`${b}/invoices/new`);
  await expect(page.getByRole("heading", { level: 1, name: "New invoice" })).toBeVisible();
  await expect(page.getByText(/Invoicing is off/)).toHaveCount(0);
});
