import { expect, test } from "@playwright/test";

import { createBusiness, signUp } from "./helpers";

// #521: an uploaded marketplace file is read into a preview ("staged") and only reaches GSTR-1 once the owner adds
// it to the returns. A marketplace file the server can't take yet shows why; a clean file of your own invoices is added, and shows\n// the success state with its link to the return.
// The rows are made up (invented order ids and amounts); the GSTIN is the e2e business's own (createBusiness).
const GSTIN = "27AAPFU0939F1ZV";
// The Amazon Merchant Tax Report (B2C) headers the reader looks for (app imports/tests/fixtures/amazon.py).
const HEADERS = [
  "Seller Gstin", "Invoice Number", "Invoice Date", "Transaction Type", "Order Id", "Shipment Id", "Shipment Item Id",
  "Shipment Date", "Order Date", "Quantity", "Hsn/sac", "Ship To State", "Ship From State", "Invoice Amount",
  "Tax Exclusive Gross", "Total Tax Amount", "Cgst Rate", "Sgst Rate", "Utgst Rate", "Igst Rate", "Compensatory Cess Rate",
  "Cgst Tax", "Sgst Tax", "Utgst Tax", "Igst Tax", "Compensatory Cess Tax", "Shipping Amount", "Gift Wrap Amount",
  "Item Promo Discount", "Fulfillment Channel", "Payment Method Code", "Credit Note No", "Credit Note Date",
];

/** Today in India (yyyy-mm-dd), the app's own day. In UTC it is still yesterday until 05:30 there, and on the first day of
 * a quarter yesterday is before the quarter a new business starts with, so its file is refused (#985). */
const today = () => new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());

/** A made-up B2C file of three sales inside Maharashtra, dated today (never before the earliest date the app takes). */
function amazonCsv(): string {
  const day = today();
  const sale = (n: number): Record<string, string> => ({
    "Seller Gstin": GSTIN, "Invoice Number": `E2E-INV-${n}`, "Invoice Date": `${day} 10:00:00`, "Transaction Type": "Shipment",
    "Order Id": `E2E-ORD-${n}`, "Shipment Id": `E2E-SHP-${n}`, "Shipment Item Id": `E2E-ITEM-${n}`, "Shipment Date": `${day} 09:00:00`,
    "Order Date": `${day} 08:00:00`, Quantity: "1", "Hsn/sac": "6109", "Ship To State": "MAHARASHTRA", "Ship From State": "MAHARASHTRA",
    "Invoice Amount": "105.00", "Tax Exclusive Gross": "100.00", "Total Tax Amount": "5.00", "Cgst Rate": "0.025", "Sgst Rate": "0.025",
    "Utgst Rate": "0.00", "Igst Rate": "0.00", "Compensatory Cess Rate": "0.00", "Cgst Tax": "2.50", "Sgst Tax": "2.50", "Igst Tax": "0.00",
    "Compensatory Cess Tax": "0.00", "Shipping Amount": "0.00", "Gift Wrap Amount": "0.00", "Item Promo Discount": "0.00",
    "Fulfillment Channel": "AFN", "Payment Method Code": "COD",
  });
  return [HEADERS, ...[1, 2, 3].map((n) => HEADERS.map((h) => sale(n)[h] ?? ""))].map((r) => r.join(",")).join("\r\n") + "\r\n";
}

// The product's own-invoices template headers (app imports/readers/own_excel.py COLUMNS; demo/make_samples.py).
const OWN_HEADERS = [
  "Seller GSTIN", "Document type", "Document number", "Document date", "Original invoice number", "Original invoice date",
  "Buyer GSTIN", "Place of supply", "HSN", "Quantity", "Unit", "Taxable value", "GST rate %", "IGST", "CGST", "SGST/UTGST",
  "Cess", "Invoice total",
];

/** Two made-up invoices inside Maharashtra, dated today, with full eight-digit HSN codes. */
function ownInvoicesCsv(): string {
  const day = today().split("-").reverse().join("-");
  const invoice = (n: number) =>
    [GSTIN, "Invoice", `E2E/${n}`, day, "", "", "", "Maharashtra", "61091000", "2", "PCS", "1000", "5", "", "25", "25", "", "1050"];
  return [OWN_HEADERS, invoice(1), invoice(2)].map((r) => r.join(",")).join("\r\n") + "\r\n";
}

test("a read file of your own invoices goes into the returns with Add to my returns", async ({ page }) => {
  await signUp(page, `e2e-confirm-${Date.now()}@example.com`);
  await createBusiness(page, undefined, ["Amazon", "Invoices made elsewhere"]);

  await page.goto(page.url().replace(/\/home$/, "/uploads")); // the side menu is folded away on a phone
  await expect(page.getByRole("heading", { level: 1, name: "Upload your reports" })).toBeVisible();

  // A marketplace file the server can't take yet: its reasons in the server's words, and no button.
  await page.getByRole("link", { name: "Add files Amazon" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Amazon" })).toBeVisible();
  const amazon = page.getByRole("main");
  await amazon.getByLabel("Choose files").setInputFiles({ name: "MTR_B2C-E2E.csv", mimeType: "text/csv", buffer: Buffer.from(amazonCsv()) });
  await amazon.getByRole("button", { name: "Upload" }).click();
  await expect(amazon.getByText("This file can't go into your returns yet")).toBeVisible({ timeout: 20_000 });
  await expect(amazon.getByRole("button", { name: "Add to my returns" })).toHaveCount(0);

  // Your own invoices: ready, then added, with a link to the return.
  await page.getByRole("navigation", { name: "Upload pages" }).getByRole("link", { name: /^Own invoices/ }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Your own sales invoices" })).toBeVisible();
  const own = page.getByRole("main");
  const list = page.getByRole("region", { name: "Your files" });
  await own.getByLabel("Choose files").setInputFiles({ name: "e2e-own-invoices.csv", mimeType: "text/csv", buffer: Buffer.from(ownInvoicesCsv()) });
  await own.getByRole("button", { name: "Upload" }).click();
  const line = list.getByText("e2e-own-invoices.csv").first(); // one line per file; opening it shows its button
  await expect(list.getByText("Not in your returns yet")).toBeVisible({ timeout: 20_000 });
  await line.click();
  await expect(list.getByText("Ready to add to your returns")).toBeVisible({ timeout: 20_000 });
  await expect(list.getByText("2 rows go into GSTR-1.")).toBeVisible();
  await list.getByRole("button", { name: "Add to my returns" }).click();

  const added = list.getByRole("status").filter({ hasText: "Added to your returns" });
  await expect(added).toBeVisible();
  await expect(added).toContainText("2 documents from this file are in your returns.");

  // Coming back, the file still shows as added: the run is confirmed on the server, not only in this page's memory.
  await page.reload();
  await line.click();
  await expect(list.getByText("Added to your returns")).toBeVisible();

  // The GSTR-1 for the file's month when the return list has it, else Filing home; either opens the filing pages.
  await list.getByRole("link", { name: /^(Open GSTR-1 for |Open GST filing$)/ }).first().click();
  await expect(page).toHaveURL(/\/b\/[0-9a-f-]{36}\/filing/);
});
