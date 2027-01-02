import { expect, test, type Page } from "@playwright/test";

import { createBusiness, fitsOneScreen, signUp } from "./helpers";

// #989: a company on each product (typed on the form, or set on several ticked products at once), the Products list
// filtered by it, and "Download stock": while Stock is off it asks to turn it on first; once on, the list as narrowed
// downloads as Excel with a file name of its own. Laptop and phone. Made-up products.

async function addProduct(page: Page, b: string, name: string, code: string, company = "") {
  await page.goto(`${b}/products/new`);
  await page.getByLabel("Name", { exact: true }).fill(name);
  if (company) await page.getByLabel("Company (optional)").fill(company);
  await page.getByLabel("Product code").fill(code);
  await page.getByLabel("Unit", { exact: true }).selectOption("NOS");
  await page.getByLabel("Sale rate per unit, excluding GST (₹)").fill("50");
  await page.getByLabel("MRP per unit, incl. GST (₹)").fill("60");
  await page.getByRole("radio", { name: "Exempt" }).check();
  await page.getByRole("button", { name: "Add product" }).click();
  await expect(page.getByText(`Added ${name}.`)).toBeVisible();
}

test("company on products, the company filter and Download stock", async ({ page }, info) => {
  test.setTimeout(180_000);
  const phone = info.project.name.startsWith("phone");
  await signUp(page, `e2e-stock-file-${Date.now()}-${info.project.name}@example.com`);
  await createBusiness(page);
  const b = `/b/${page.url().match(/\/b\/([0-9a-f-]{36})\//)![1]}`;

  await addProduct(page, b, "Demo hair oil", "DC-1", "Demo Cosmetics");
  await addProduct(page, b, "Demo face wash", "DC-2");
  await addProduct(page, b, "Plain soap", "PS-1");
  await addProduct(page, b, "Demo Cosmetics lip balm", "DC-3");

  // Set one company on a ticked product; the box suggests the companies already used.
  await page.goto(`${b}/products`);
  await page.getByRole("checkbox", { name: "Tick Demo face wash" }).check();
  await page.getByLabel("Company for the ticked products").fill("Demo Cosmetics");
  await page.getByRole("button", { name: "Set company on 1 product" }).click();
  await expect(page.getByText("Company set to Demo Cosmetics on 1 product.")).toBeVisible();
  await expect(page.getByRole("row").filter({ hasText: "Demo face wash" }).getByText("Demo Cosmetics")).toBeVisible();

  // A product whose own name holds a company already used is suggested, and set only once confirmed.
  await page.getByRole("button", { name: "Review and set" }).click();
  await page.getByRole("button", { name: "Set company on 1 product" }).click();
  await expect(page.getByText("Company set on 1 product.")).toBeVisible();
  await expect(page.getByRole("row").filter({ hasText: "Demo Cosmetics lip balm" }).locator("td[data-label=Company]")).toHaveText("Demo Cosmetics");

  // Filter by it, then by no company.
  await page.getByLabel("Company", { exact: true }).selectOption("Demo Cosmetics");
  await expect(page).toHaveURL(/company=Demo\+Cosmetics/);
  await expect(page.getByRole("link", { name: "Plain soap" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Demo hair oil" })).toBeVisible();
  await page.getByLabel("Company", { exact: true }).selectOption("-");
  await expect(page.getByRole("link", { name: "Plain soap" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Demo hair oil" })).toHaveCount(0);

  // Stock is off for every new business: the button asks to turn it on, with the links to do it.
  await page.getByRole("button", { name: "Download stock" }).click();
  const off = page.getByRole("dialog", { name: "Turn on Stock first" });
  await expect(off.getByRole("link", { name: "Update the quantities of your current products" })).toBeVisible();
  await off.getByRole("link", { name: "Turn on Stock" }).click();
  await page.getByRole("radio", { name: "Track stock", exact: true }).check();
  await page.getByRole("button", { name: "Save" }).click();
  await page.getByRole("button", { name: "Yes, turn on stock" }).click();
  await page.getByRole("link", { name: "Update the quantities of your current products" }).click();

  // An opening stock for one product, from its In stock figure.
  await page.getByRole("row").filter({ hasText: "Demo hair oil" }).getByRole("link", { name: /NOS/ }).click();
  await page.getByRole("radio", { name: "Opening stock" }).check();
  await page.getByLabel("Quantity (NOS)").fill("12");
  await page.getByRole("button", { name: "Save opening stock" }).click();
  await expect(page.getByText("Opening stock of 12 NOS saved.")).toBeVisible();

  await page.goto(`${b}/products?company=Demo+Cosmetics`);
  await expect(page.getByText(/Sales on Amazon, Flipkart and Meesho and invoices made outside Kartaa don.t change it/)).toBeVisible();
  await expect(page.getByRole("row").filter({ hasText: "Demo hair oil" }).getByRole("link", { name: "12 NOS" })).toBeVisible();
  if (!phone) await fitsOneScreen(page);
  await page.getByRole("button", { name: "Download stock" }).click();
  const dialog = page.getByRole("dialog", { name: "Download stock" });
  await expect(dialog.getByText(/Demo Cosmetics's products/)).toBeVisible();
  const download = page.waitForEvent("download");
  await dialog.getByRole("button", { name: "Excel" }).click();
  expect((await download).suggestedFilename()).toMatch(/^Stock Demo Cosmetics \d{4}-\d{2}-\d{2} \d{2}-\d{2}\.xlsx$/);
  await expect(dialog.getByText(/Your Excel file is downloading/)).toBeVisible();

  // Ticked products alone (Pankaj, 2027-01-02: "if someone want to select some rows").
  await dialog.getByRole("button", { name: "Close" }).click();
  await page.getByRole("checkbox", { name: "Tick Demo hair oil" }).check();
  await page.getByRole("button", { name: "Download stock" }).click();
  await expect(dialog.getByText(/the 1 product you ticked/)).toBeVisible();
  const ticked = page.waitForEvent("download");
  await dialog.getByRole("button", { name: "Excel" }).click();
  expect((await ticked).suggestedFilename()).toMatch(/^Stock \d{4}-\d{2}-\d{2} \d{2}-\d{2}\.xlsx$/);
});
