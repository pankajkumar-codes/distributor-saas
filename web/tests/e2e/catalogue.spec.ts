import { expect, test, type Page } from "@playwright/test";

import { createBusiness, fitsOneScreen, noSeriousAxeFindings, signUp } from "./helpers";

// Mocks v16 catalogue screens (#398): the product form saves an MRP (required since D-107), the lists page five at a
// time, and every catalogue screen fits one laptop screen. Laptop only: phone views may scroll.

// HEIC, which no reader takes (not even the demo's practice AI reader, #595), so the bill is a blank draft to type in.
const HEIC = Buffer.concat([Buffer.from([0, 0, 0, 0x18]), Buffer.from("ftypheic"), Buffer.from("e2e catalogue photo ".repeat(8))]);

async function addProduct(page: Page, businessId: string, name: string, code: string, mrp: string) {
  await page.goto(`/b/${businessId}/products/new`);
  await page.getByLabel("Name", { exact: true }).fill(name);
  await page.getByLabel("Product code").fill(code);
  await page.getByLabel("Unit", { exact: true }).selectOption("NOS");
  await page.getByLabel("Sale rate per unit, excluding GST (₹)").fill("50");
  await page.getByLabel("MRP per unit, incl. GST (₹)").fill(mrp);
  await page.getByRole("radio", { name: "Exempt" }).check();
  await page.getByRole("button", { name: "Add product" }).click();
  await expect(page.getByText(`Added ${name}.`)).toBeVisible();
}

test("catalogue screens: MRP, sorting, rows per page, one screen each", async ({ page }, info) => {
  test.skip(info.project.name.startsWith("phone"), "the one-screen rule is for laptops");
  test.setTimeout(180_000);
  await signUp(page, `e2e-catalogue-${Date.now()}@example.com`);
  await createBusiness(page);
  const businessId = page.url().match(/\/b\/([0-9a-f-]{36})\//)![1];
  const b = `/b/${businessId}`;

  // Eleven products: one more than the smallest page, each with its MRP.
  await addProduct(page, businessId, "Product A", "E2E-A", "60.50");
  for (const x of ["B", "C", "D", "E", "F", "G", "H", "I", "J", "K"]) await addProduct(page, businessId, `Product ${x}`, `E2E-${x}`, "55");

  await page.goto(`${b}/products`);
  await expect(page.getByRole("row").filter({ hasText: "Product A" }).getByText("₹60.50")).toBeVisible();
  await expect(page.getByRole("row").filter({ hasText: "Product B" }).getByText("₹55.00")).toBeVisible();
  await expect(page.getByRole("row")).toHaveCount(12); // the head and every product (#795)
  await fitsOneScreen(page); // the rows scroll inside the panel; the headings and page buttons stay on the screen
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.getByRole("link", { name: "Product K" }).scrollIntoViewIfNeeded();
  await expect(page.getByRole("button", { name: "MRP" })).toBeInViewport();
  await expect(page.getByLabel("Rows per page")).toBeInViewport();
  await page.setViewportSize({ width: 1920, height: 1080 });
  await expect(page.getByRole("link", { name: "Product K" })).toBeInViewport(); // a big screen shows them all

  // From page 2, a sort covers the whole list and starts on page 1; Next keeps it (#796).
  await page.getByLabel("Rows per page").selectOption("10");
  await expect(page.getByRole("row")).toHaveCount(11);
  await page.getByRole("button", { name: "Next" }).click();
  await expect(page).toHaveURL(/page=2/);
  await expect(page.getByRole("row")).toHaveCount(2);
  await page.getByRole("button", { name: "MRP" }).click();
  await page.getByRole("button", { name: "MRP" }).click();
  await expect(page).toHaveURL(/\?per=10&sort=-mrp$/);
  await expect(page.getByRole("row").nth(1)).toContainText("Product A"); // ₹60.50, the highest
  await page.getByRole("button", { name: "Next" }).click();
  await expect(page.getByRole("row").nth(1)).toContainText("Product K"); // equal MRPs keep the code order
  await noSeriousAxeFindings(page);

  // The product form keeps the MRP, and it can't be cleared (D-107).
  await page.goto(`${b}/products`);
  await page.getByRole("link", { name: "Product A" }).click();
  await expect(page.getByLabel("MRP per unit, incl. GST (₹)")).toHaveValue("60.50");
  // A saved product is one page that scrolls (Pankaj, 2026-12-25, #797): details, rate history, archive. Its stock
  // section shows only once the business turns Stock on, and every business starts with it off (#800).
  await expect(page.getByRole("heading", { name: "Stock history" })).toHaveCount(0);
  await page.getByLabel("MRP per unit, incl. GST (₹)").fill("");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Enter the MRP, the price per unit with GST included.")).toBeVisible();
  await page.getByLabel("MRP per unit, incl. GST (₹)").fill("61");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Saved. Invoices already finalized keep the details they were issued with.")).toBeVisible();
  await page.goto(`${b}/products?q=E2E-A`);
  await expect(page.getByRole("row").filter({ hasText: "Product A" }).getByText("₹61.00").first()).toBeVisible(); // MRP, and the exempt rate that follows it

  await page.goto(`${b}/products/new`);
  await expect(page.getByRole("group", { name: "GST treatment" })).toBeVisible();
  await fitsOneScreen(page);

  // A customer, its page and the list.
  await page.goto(`${b}/customers/new`);
  await fitsOneScreen(page);
  await page.getByLabel("Name", { exact: true }).fill("Asha Stores");
  await page.getByRole("group", { name: "Billing address" }).getByLabel("State", { exact: true }).selectOption("27");
  await page.getByRole("button", { name: "Add customer" }).click();
  await expect(page.getByText("Added Asha Stores.")).toBeVisible();
  await fitsOneScreen(page);
  await page.getByRole("link", { name: "Asha Stores" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Asha Stores" })).toBeVisible();
  // A saved customer is one page that scrolls, like a saved product (#797): details, addresses, then archive or
  // delete below, with no tabs (Pankaj, 2026-12-26, #837).
  await expect(page.getByRole("tab")).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Archive or delete" })).toBeAttached();

  // The old Stock page opens Products (#800), then import, purchases and the plan.
  await page.goto(`${b}/stock`);
  await expect(page).toHaveURL(new RegExp(`${b}/products$`));
  await expect(page.getByRole("heading", { level: 1, name: /Products/ })).toBeVisible();
  await expect(page.getByRole("columnheader", { name: "In stock" })).toHaveCount(0);

  await page.goto(`${b}/products/import`);
  await expect(page.getByRole("heading", { level: 1, name: "Import products" })).toBeVisible();
  // #425: the template is a plain link to a static file, so the browser itself downloads it.
  const download = page.waitForEvent("download");
  await page.getByRole("link", { name: "Download the template" }).click();
  expect((await download).suggestedFilename()).toBe("products-template.csv");
  await fitsOneScreen(page);

  await page.goto(`${b}/purchases`);
  await expect(page.getByRole("heading", { level: 1, name: "Purchase invoices" })).toBeVisible();
  await page.getByLabel("Choose a bill for goods you'll sell (PDF, JPG, PNG or HEIC)").setInputFiles({ name: "catalogue-bill.heic", mimeType: "image/heic", buffer: HEIC });
  const toCheck = page.getByRole("row", { name: /catalogue-bill\.heic/ }).getByRole("link", { name: /Invoice to type in/ });
  await expect(toCheck).toBeVisible({ timeout: 20_000 });
  await fitsOneScreen(page);
  await toCheck.click();
  await expect(page.getByRole("heading", { level: 1, name: "Check this invoice" })).toBeVisible();
  await fitsOneScreen(page);

  // #412: a read invoice with every field hard to read still fits. No reader runs locally, so the draft is
  // dressed up in the browser as if one had read it. ai_outcome is cleared too: the HEIC upload's "AI can't read HEIC"
  // reason (#851) belongs to a file nothing read, never to a text reading of a PDF.
  const LINE_FIELDS = ["hsn", "quantity", "unit", "taxable_value", "gst_rate", "igst", "cgst", "sgst", "cess"];
  await page.route(/\/purchase-drafts\/[0-9a-f-]{36}$/, async (route) => {
    const res = await route.fetch();
    const body = await res.json();
    const line = { id: "l-e2e", line_no: 1, page: 1, hsn: "3401", quantity: "1", unit: "NOS", taxable_value: "10.00", gst_rate: "18", igst: null, cgst: "0.90", sgst: "0.90", cess: null, unclear: LINE_FIELDS };
    await route.fulfill({ response: res, json: { ...body, reader: "pdf_text_v1", ai_outcome: null, unclear: ["supplier_gstin", "doc_number", "doc_date", "invoice_total"], lines: [line, { ...line, id: "l-e2e-2", line_no: 2 }] } });
  });
  await page.reload();
  await expect(page.getByLabel("HSN, line 1")).toHaveValue("3401");
  await expect(page.locator("input.unclear")).toHaveCount(4 + LINE_FIELDS.length);
  await expect(page.getByLabel("HSN, line 1")).toHaveAccessibleDescription("Hard to read. Please check.");
  await fitsOneScreen(page);
  await page.unroute(/\/purchase-drafts\/[0-9a-f-]{36}$/);

  await page.goto(`${b}/settings/plan`);
  await expect(page.getByRole("heading", { name: "Free during our launch" })).toBeVisible(); // no price and no count while everything is free (#818)
  await fitsOneScreen(page);
});
