import { expect, test, type Page } from "@playwright/test";

import { fitsOneScreen, noSeriousAxeFindings, signUp } from "./helpers";

// The R2 happy path in a real browser (R2-M8): business type, a purchase invoice kept as a photo and typed in, confirm
// into products and stock, the selling price, a practice sales invoice that takes the stock out, and its PDF request.
// Needs `sales.finalize.enabled` on (tests/e2e/enable-finalize.sql). Not covered here: the 11th-invoice block (it needs
// FREE_FOR_NOW off, a code constant; the backend tests cover it) and the PDF file itself (the renderer Lambda does not run
// locally; CI's `renderer` job tests the template).

// A tiny HEIC photo: the server checks the file's first bytes. No reader takes HEIC (not even the demo's practice AI
// reader, #595), so it gets a blank draft to type in.
const HEIC = Buffer.concat([Buffer.from([0, 0, 0, 0x18]), Buffer.from("ftypheic"), Buffer.from("e2e purchase photo ".repeat(8))]);
// A tiny JPEG: in this run (DEMO_READERS=1) the practice AI reader fills it in with a made-up bill (#595).
const JPEG = Buffer.concat([Buffer.from([0xff, 0xd8, 0xff, 0xe0]), Buffer.from("e2e purchase photo ".repeat(8))]);

async function createDistributor(page: Page) {
  await page.getByLabel("GSTIN").fill("27AAPFU0939F1ZV");
  await page.getByLabel("Legal name (as on GST certificate)").fill("E2E Distributors Private Limited");
  await page.getByLabel("Address line 1").fill("12 Market Road");
  await page.getByLabel("City or town").fill("Pune");
  await page.getByLabel("PIN code").fill("411001");
  await page.getByRole("checkbox", { name: "Distributor" }).check();
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("radio", { name: "Both", exact: true }).check();
  await page.getByRole("checkbox", { name: "Amazon" }).check();
  await page.getByRole("radio", { name: "Quarterly (QRMP)" }).check();
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("group", { name: "Turnover this financial year (declared)" }).getByRole("radio", { name: "Up to the limit for quarterly filing (QRMP)" }).check();
  await page.getByRole("radio", { name: "No", exact: true }).check();
  await page.getByLabel("GST registration type").selectOption("regular"); // #869
  await page.getByRole("button", { name: "Finish and go to Home" }).click();
  await expect(page).toHaveURL(/\/b\/[0-9a-f-]{36}\/home$/);
}

test("R2: purchase, stock, price, practice invoice, PDF request", async ({ page }, info) => {
  test.setTimeout(120_000);
  await signUp(page, `e2e-r2-${info.project.name}-${Date.now()}@example.com`);
  await createDistributor(page);
  const businessId = page.url().match(/\/b\/([0-9a-f-]{36})\//)![1];

  // Stock is off for every new business (#800): the owner turns it on in Settings.
  await page.goto(`/b/${businessId}/settings/stock`);
  await expect(page.getByRole("radio", { name: "Don't track stock" })).toBeChecked();
  await page.getByRole("radio", { name: "Track stock", exact: true }).check();
  await page.getByRole("button", { name: "Save" }).click();
  await page.getByRole("button", { name: "Yes, turn on stock" }).click();
  await expect(page.getByText("Saved. Stock is on.", { exact: false })).toBeVisible();

  // A customer to sell to.
  await page.goto(`/b/${businessId}/customers/new`);
  await page.getByLabel("Name", { exact: true }).fill("Asha Stores");
  await page.getByRole("group", { name: "Billing address" }).getByLabel("State", { exact: true }).selectOption("27");
  await page.getByRole("button", { name: "Add customer" }).click();
  await expect(page.getByText("Added Asha Stores.")).toBeVisible(); // adding lands on the Customers list

  // Upload a photo of a supplier invoice: it is kept and the business types it in.
  await page.goto(`/b/${businessId}/purchases`);
  await expect(page.getByRole("heading", { name: "Purchase invoices" })).toBeVisible();
  await page.getByLabel("Choose a bill for goods you'll sell (PDF, JPG, PNG or HEIC)").setInputFiles({ name: "supplier-bill.heic", mimeType: "image/heic", buffer: HEIC });
  const toCheck = page.getByRole("row", { name: /supplier-bill\.heic/ }).getByRole("link", { name: /Invoice to type in/ });
  await expect(toCheck).toBeVisible({ timeout: 20_000 });
  await noSeriousAxeFindings(page);
  await toCheck.click();
  await expect(page.getByRole("heading", { name: "Check this invoice" })).toBeVisible();

  await page.getByLabel("Supplier GSTIN").fill("29AABCT1332L1ZA");
  await page.getByLabel("Supplier name (optional)").fill("Bright Wholesale");
  await page.getByLabel("Invoice number").fill("BW-1001");
  await page.getByLabel("Invoice date").fill("2026-11-10");
  // The blank draft already has one empty line to fill in.
  await page.getByLabel("Product name, line 1").fill("Neem soap");
  await page.getByLabel("HSN, line 1").fill("340111");
  await page.getByLabel("Quantity, line 1").fill("10");
  await page.getByLabel("Unit, line 1").fill("NOS");
  await page.getByLabel("Taxable value, line 1").fill("500");
  await page.getByLabel("GST rate %, line 1").fill("18");
  await page.getByLabel("IGST, line 1").fill("90");
  await page.getByLabel("Product code, line 1").fill("SOAP-E2E");
  await page.getByLabel("Unit code (UQC), line 1").fill("NOS");
  await page.getByLabel("Tax category, line 1").selectOption("taxable");
  await page.getByLabel("GST rate applies from, line 1").fill("2025-09-22");
  await noSeriousAxeFindings(page);
  // #642: wait for the server's answer to the confirm before leaving the page. Going to the stock page straight after
  // the click let the navigation cancel the confirm request before it was sent (seen on phone-360 in CI), so the stock
  // page loaded with nothing on it and never would.
  const confirmed = page.waitForResponse((r) => /\/purchase-drafts\/[0-9a-f-]{36}\/confirm$/.test(r.url()) && r.request().method() === "POST");
  await page.getByRole("button", { name: "Confirm and add to my products" }).click();
  expect((await confirmed).status()).toBe(201);
  await expect(page.getByText("Confirmed. 1 line added to your products and stock")).toBeVisible();

  // The stock is there on Products (#800) and the product still needs a selling price per 1 qty.
  await page.goto(`/b/${businessId}/products`);
  const stockRow = page.getByRole("row").filter({ hasText: "Neem soap" });
  await expect(stockRow).toBeVisible({ timeout: 15_000 });
  await expect(stockRow.getByRole("link", { name: "10 NOS" })).toBeVisible();
  await expect(stockRow.getByText("Price needed")).toBeVisible();
  await stockRow.getByRole("link", { name: "Neem soap" }).click();
  await page.getByLabel("Sale rate per unit, excluding GST (₹)").fill("80");
  await page.getByLabel("MRP per unit, incl. GST (₹)").fill("94.40");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Saved.", { exact: false }).first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "Stock history" })).toBeVisible();

  // A practice invoice from the catalogue.
  await page.goto(`/b/${businessId}/invoices/new`);
  await page.getByLabel("Find a customer").fill("Asha");
  await page.getByRole("button", { name: "Asha Stores" }).click();
  await page.getByLabel("Add a product").fill("Neem");
  await page.getByRole("checkbox", { name: /Neem soap/ }).check();
  await page.getByLabel("Quantity of Neem soap").fill("3");
  // Mocks v16: the product shows its HSN, GST and unit under the name, and the whole form fits one laptop screen.
  await expect(page.getByRole("region", { name: "Items" }).getByRole("row").filter({ hasText: "Neem soap" })).toContainText("HSN 340111 · GST 18% · NOS");
  if (!info.project.name.startsWith("phone")) await fitsOneScreen(page);
  await page.getByRole("button", { name: /^Save/ }).click();
  await expect(page.getByRole("heading", { name: "Draft invoice" })).toBeVisible();
  // D-107: the MRP was set on the product page above (#800: the old Stock page's price box is gone), so the line's rate
  // comes from it.
  await expect(page.getByLabel("Rate of Neem soap, excluding GST")).toHaveValue("80.00"); // 94.40 / 1.18
  await page.getByRole("button", { name: /^Create (practice )?invoice/ }).click();
  await expect(page.getByRole("heading", { name: "Invoice issued" })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText("Practice invoice.")).toBeVisible();
  await expect(page.getByText(/Not for customers: it is not a tax invoice and is not in any GST return\./)).toBeVisible();
  // The issued page shows the buyer, the line with its tax split and the totals, and fits the screen.
  await expect(page.getByText("Asha Stores").first()).toBeVisible();
  const line = page.getByRole("row").filter({ hasText: "Neem soap" });
  await expect(line).toContainText("HSN 340111");
  await expect(line).toContainText("3 NOS");
  await expect(line).toContainText("CGST");
  await expect(line).toContainText("SGST");
  await expect(page.getByRole("heading", { name: "Totals" })).toBeVisible();
  await expect(page.getByText("Taxable value", { exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await noSeriousAxeFindings(page);
  if (!info.project.name.startsWith("phone")) await fitsOneScreen(page);

  // The PDF is asked for in the background; the button survives a reload.
  const asked = page.waitForResponse((r) => /\/documents\/[0-9a-f-]{36}\/pdf$/.test(r.url()) && r.request().method() === "POST");
  await page.getByRole("button", { name: "Download practice PDF" }).click();
  expect((await asked).status()).toBe(202);
  await expect(page.getByRole("button", { name: "Download practice PDF" })).toBeVisible();

  // The invoice is read from the server: from the list, on another visit, it is still there with its PDF button.
  await page.goto(`/b/${businessId}/documents`);
  await expect(page.getByRole("heading", { name: "Issued invoices" })).toBeVisible();
  const issued = page.getByRole("row").filter({ hasText: "Asha Stores" });
  await expect(issued.getByText("Practice", { exact: true })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Pages of invoices" })).toBeVisible();
  if (!info.project.name.startsWith("phone")) {
    // Mocks v16 one-screen rule: the lists page instead of scrolling, and Home with its tabs fits too.
    await fitsOneScreen(page);
    await page.goto(`/b/${businessId}/drafts`);
    await expect(page.getByRole("heading", { name: "Draft invoices" })).toBeVisible();
    await fitsOneScreen(page);
    await page.goto(`/b/${businessId}/home`);
    await page.getByRole("tab", { name: "Recent invoices" }).click();
    await expect(page.getByRole("row").filter({ hasText: "Asha Stores" })).toBeVisible();
    await fitsOneScreen(page);
    // The top bar finds the invoice by its buyer.
    await page.getByRole("combobox", { name: "Search invoices, customers and products" }).fill("Asha");
    await expect(page.getByRole("region", { name: "Invoices" }).getByRole("link", { name: /Asha Stores/ })).toBeVisible();
    await page.goto(`/b/${businessId}/documents`);
  }
  await issued.getByRole("link").click();
  await expect(page.getByRole("button", { name: "Download practice PDF" })).toBeVisible();

  // Stock went down by what was sold, and the plan page says invoices are free, with no price (#818).
  await page.goto(`/b/${businessId}/products`);
  await expect(page.getByRole("row").filter({ hasText: "Neem soap" }).getByRole("link", { name: "7 NOS" })).toBeVisible();
  await page.goto(`/b/${businessId}/settings/plan`);
  await expect(page.getByRole("heading", { name: "Free during our launch" })).toBeVisible();
  await expect(page.getByText(/₹/)).toHaveCount(0);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  await noSeriousAxeFindings(page);

  // #595: a JPG photo is read by AI (here the demo's practice reader) and waits to be checked; nothing is saved yet.
  await page.goto(`/b/${businessId}/purchases`);
  await page.getByLabel("Choose a bill for goods you'll sell (PDF, JPG, PNG or HEIC)").setInputFiles({ name: "ai-bill.jpg", mimeType: "image/jpeg", buffer: JPEG });
  const aiRow = page.getByRole("row", { name: /ai-bill\.jpg/ });
  await expect(aiRow.getByText("Read by AI: check it")).toBeVisible({ timeout: 20_000 });
  await aiRow.getByRole("link").click();
  await expect(page.getByText(/Practice reading \(demo only\)/)).toBeVisible();
  await expect(page.getByLabel("Supplier name (optional)")).toHaveValue("Practice Traders (demo)");
  await noSeriousAxeFindings(page);
});
