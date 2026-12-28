import { expect, test } from "@playwright/test";

import { fitsOneScreen, noSeriousAxeFindings, signUp } from "./helpers";

// #816: each answer to "What do you need?" gives its own Home and menu, with nothing asked that doesn't apply.
for (const need of ["Only GST returns", "Only invoices"] as const) {
  test(`sign up for: ${need}`, async ({ page }, info) => {
    const phone = info.project.name.startsWith("phone");
    const fits = async () => {
      await info.attach("step", { body: await page.screenshot({ fullPage: true }), contentType: "image/png" });
      await noSeriousAxeFindings(page);
      if (!phone) await fitsOneScreen(page);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
    };
    await signUp(page, `e2e-need-${need.length}-${info.project.name}-${Date.now()}@example.com`);
    await page.getByLabel("GSTIN").fill("27AAPFU0939F1ZV");
    await page.getByLabel("Legal name (as on GST certificate)").fill("E2E Traders Private Limited");
    await page.getByLabel("Address line 1").fill("12 Market Road");
    await page.getByLabel("City or town").fill("Pune");
    await page.getByLabel("PIN code").fill("411001");
    await page.getByRole("button", { name: "Continue" }).click();
    await page.getByRole("button", { name: "Continue" }).click();
    await fits(); // every message showing is the tallest this step gets
    await page.getByRole("radio", { name: need }).check();
    if (need === "Only invoices") await expect(page.getByRole("checkbox")).toHaveCount(0);
    else await page.getByRole("checkbox", { name: "Meesho" }).check();
    await page.getByRole("radio", { name: "Quarterly (QRMP)" }).check();
    await fits();
    await page.getByRole("button", { name: "Continue" }).click();
    await page.getByRole("group", { name: "Turnover this financial year (declared)" }).getByRole("radio", { name: "Up to the limit for quarterly filing (QRMP)" }).check();
    await page.getByRole("radio", { name: "No", exact: true }).check();
    await page.getByLabel("GST registration type").selectOption("regular"); // #869
    await fits();
    await page.getByRole("button", { name: "Finish and go to Home" }).click();
    await expect(page).toHaveURL(/\/home$/);
    const makesInvoices = need === "Only invoices";
    await expect(page.getByText("Add your first product").filter({ visible: true })).toHaveCount(makesInvoices ? 2 : 0);
    if (phone) await page.getByRole("button", { name: "More" }).click();
    const menu = page.getByRole("navigation", { name: phone ? "All screens" : "Main" });
    await expect(menu.getByRole("link", { name: "GSTR-1" })).toBeVisible();
    await expect(menu.getByRole("link", { name: "Upload your reports" })).toHaveCount(makesInvoices ? 0 : 1);
    await expect(menu.getByRole("link", { name: "New invoice" })).toHaveCount(makesInvoices ? 1 : 0);
    await info.attach("home", { body: await page.screenshot(), contentType: "image/png" });
  });
}

test("create the business with a GSTIN and land on its Home", async ({ page }, info) => {
  await signUp(page, `e2e-onboard-${info.project.name}-${Date.now()}@example.com`);
  await expect(page.getByRole("option", { name: "Maharashtra (27)" }).first()).toBeAttached();
  await noSeriousAxeFindings(page);

  await page.getByLabel("GSTIN").fill("27AAPFU0939F1ZV");
  await expect(page.getByText(/Format and check digit look right\. State code 27 \(Maharashtra\)/)).toBeVisible();
  await page.getByLabel("Legal name (as on GST certificate)").fill("E2E Traders Private Limited");
  await page.getByLabel("Address line 1").fill("12 Market Road");
  await page.getByLabel("City or town").fill("Pune");
  await page.getByLabel("PIN code").fill("411001");
  await expect(page.getByLabel("State", { exact: true })).toHaveValue("27");
  await noSeriousAxeFindings(page);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow).toBeLessThanOrEqual(0);

  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByRole("heading", { name: "How you will use Kartaa" })).toBeVisible();
  await page.getByRole("radio", { name: "Both", exact: true }).check();
  await page.getByRole("checkbox", { name: "Amazon" }).check();
  await page.getByRole("radio", { name: "Quarterly (QRMP)" }).check();
  await noSeriousAxeFindings(page);
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("group", { name: "Turnover this financial year (declared)" }).getByRole("radio", { name: "Up to the limit for quarterly filing (QRMP)" }).check();
  const lastYear = page.getByRole("group", { name: /^What was your turnover last financial year \(FY \d{4}-\d{2}\)\? \(optional\)$/ });
  await lastYear.getByRole("radio", { name: "Up to the limit for quarterly filing (QRMP)" }).check();
  await page.getByRole("radio", { name: "No", exact: true }).check();
  await page.getByLabel("GST registration type").selectOption("regular"); // #869
  await noSeriousAxeFindings(page);
  await page.getByRole("button", { name: "Finish and go to Home" }).click();
  await expect(page.getByRole("heading", { name: /^(Welcome|Good (morning|afternoon|evening))/ })).toBeVisible();
  expect(page.url()).toMatch(/\/b\/[0-9a-f-]{36}\/home$/);
  await expect(page.getByText("E2E Traders Private Limited").filter({ visible: true }).first()).toBeVisible(); // sidebar on desktop, top bar on phone
  // Whether Home shows a rule 61A warning depends on today's date against the window, so
  // the unit tests cover the warning words. The details and the frequency are both done.
  // Home's next step (mocks v16): the setup path, details, frequency and marketplaces done, one button for the next step.
  const setup = page.getByRole("region", { name: "Finish setting up your business" });
  await expect(setup.getByText("Step 4 of 6")).toBeVisible();
  await expect(setup.getByRole("link", { name: /Add your first product/ })).toHaveAttribute("href", /\/products$/);
  await expect(setup.getByText("Invite your CA or a teammate")).toBeVisible();
  if (!info.project.name.startsWith("phone")) await fitsOneScreen(page);
  // Filing home (R1-M2): the server's deadlines, each a real date from refdata (D-106, #424).
  await page.goto(page.url().replace(/\/home$/, "/filing"));
  await expect(page.getByRole("heading", { name: "Your GST filing" })).toBeVisible();
  await expect(page.getByRole("table").getByText("GSTR-1").first()).toBeVisible();
  await expect(page.getByRole("table").getByText("Unless the government extends it").first()).toBeVisible();
  await noSeriousAxeFindings(page);
  await page.getByRole("link", { name: "Home", exact: true }).first().click();
  await expect(page.getByRole("region", { name: "Finish setting up your business" })).toBeVisible();

  // The (still empty) customers list; add one, find it, go back Home.
  const homeUrl = page.url();
  await page.goto(homeUrl.replace(/\/home$/, "/customers"));
  await expect(page.getByRole("heading", { level: 1, name: "Customers" })).toBeVisible();
  await expect(page.getByText("No customers yet", { exact: true })).toBeVisible();
  await noSeriousAxeFindings(page);
  await page.getByRole("link", { name: "New customer" }).click();
  await page.getByLabel("Name", { exact: true }).fill("Asha Stores");
  await page.getByRole("group", { name: "Billing address" }).getByLabel("State", { exact: true }).selectOption("27");
  await page.getByLabel("Credit days").fill("15");
  await noSeriousAxeFindings(page);
  await page.getByRole("button", { name: "Add customer" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Customers" })).toBeVisible(); // adding lands on the list
  await expect(page.getByText("Added Asha Stores.")).toBeVisible();
  const customer = page.getByRole("row").filter({ hasText: "Asha Stores" });
  await expect(customer.getByText("None")).toBeVisible();
  await expect(customer.getByText("Maharashtra")).toBeVisible();
  await expect(customer.getByRole("link", { name: "Asha Stores" })).toBeVisible();
  const overflowC = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflowC).toBeLessThanOrEqual(0);
  await page.goto(homeUrl);

  // The checklist's product step opens the (still empty) products list.
  await setup.getByRole("link", { name: "Add your first product" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Products" })).toBeVisible();
  await expect(page.getByText("No products yet", { exact: true })).toBeVisible();
  await noSeriousAxeFindings(page);

  // Add one, then find it in the list (cards at 360 px, a table at 1280 px).
  await page.getByRole("link", { name: "New product" }).click();
  await page.getByLabel("Product code").fill("SOAP-1");
  await page.getByLabel("Name", { exact: true }).fill("Neem soap");
  await page.getByLabel("HSN (optional)").fill("3401");
  await page.getByLabel("Unit", { exact: true }).selectOption("NOS");
  await page.getByLabel("Sale rate per unit, excluding GST (₹)").fill("1234.5");
  await page.getByLabel("MRP per unit, incl. GST (₹)").fill("1456.71");
  await page.getByRole("radio", { name: "Taxable" }).check();
  await page.getByLabel("GST rate", { exact: true }).selectOption("18");
  await noSeriousAxeFindings(page);
  await page.getByRole("button", { name: "Add product" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Products" })).toBeVisible(); // adding lands on the list
  await expect(page.getByText("Added Neem soap.")).toBeVisible();
  await page.getByRole("link", { name: "Neem soap" }).click();
  await expect(page.getByRole("heading", { name: "Neem soap" })).toBeVisible();
  // The product page is one page (#797): the rate history sits below the details.
  const rates = page.locator("section", { has: page.getByRole("heading", { name: "GST rate history" }) });

  // The rate history says where the rate came from and when; a rate has no "confirmed with CA" mark (#832).
  const history = rates.getByRole("table").getByRole("row").filter({ hasText: "18%" });
  await expect(history.getByText(/^Typed in, /)).toBeVisible();
  await expect(rates.getByText(/confirmed/i)).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Mark confirmed" })).toHaveCount(0);
  await noSeriousAxeFindings(page);
  const overflow3 = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow3).toBeLessThanOrEqual(0);
  await page.getByRole("main").getByRole("link", { name: "Products" }).click();
  const row = page.getByRole("row").filter({ hasText: "Neem soap" });
  await expect(row.getByText("₹1,234.50")).toBeVisible();
  await expect(row.getByText("18%")).toBeVisible();
  await expect(row.getByText(/confirmed/i)).toHaveCount(0);
  await noSeriousAxeFindings(page);
  const overflow2 = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow2).toBeLessThanOrEqual(0);
  await noSeriousAxeFindings(page);

  // Import a file: one new product, one change to Neem soap, one row with a bad HSN.
  await page.getByRole("link", { name: "Import from a file" }).click();
  const csv = [
    "code,name,hsn,unit,sale_rate,gst_rate,gst_rate_valid_from,barcode,tax_category,has_cess",
    "SOAP-2,Rose soap,3401,NOS,40,18,2025-09-22,,taxable,no",
    "SOAP-1,Neem soap,3401,NOS,1300,18,2025-09-22,,taxable,no",
    "SOAP-3,Bad soap,34X,NOS,10,18,2025-09-22,,taxable,no",
  ].join("\r\n");
  await page.getByLabel("File").setInputFiles({ name: "products.csv", mimeType: "text/csv", buffer: Buffer.from(csv) });
  await page.getByRole("button", { name: "Upload and check" }).click();
  await expect(page.getByRole("heading", { name: "products.csv" })).toBeVisible({ timeout: 15000 });
  const count = (label: string) => page.locator("dl.kvs > div").filter({ has: page.getByText(label, { exact: true }) }).locator("dd");
  await expect(count("New products")).toHaveText("1");
  await expect(count("Changes to existing products")).toHaveText("1");
  await expect(count("Unchanged")).toHaveText("0");
  await expect(count("Rows with errors")).toHaveText("1");
  const changed = page.getByRole("row").filter({ hasText: "SOAP-1" });
  await expect(changed.getByText(/→ 1300/)).toBeVisible();
  await expect(page.getByRole("row").filter({ hasText: "SOAP-3" }).getByText("Has errors")).toBeVisible();
  await noSeriousAxeFindings(page);
  const overflow4 = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow4).toBeLessThanOrEqual(0);
  await page.getByRole("button", { name: "Import 2 products" }).click();
  await expect(page.getByText(/Imported: 2 applied/)).toBeVisible({ timeout: 15000 });
  await page.getByRole("link", { name: "Go to products" }).click();
  await expect(page.getByRole("row").filter({ hasText: "Rose soap" }).getByText("18%")).toBeVisible();
  await expect(page.getByRole("row").filter({ hasText: "Neem soap" }).getByText("₹1,300.00")).toBeVisible();

  // Settings from Home: change the trade name, then see the frequency chosen at sign-up.
  await page.goto(homeUrl);
  await page.goto(homeUrl.replace(/\/home$/, "/settings"));
  // Business setup shows what is saved (mocks v16); Change opens the form on the same page.
  await expect(page.getByRole("main").getByText("E2E Traders Private Limited")).toBeVisible();
  await expect(page.getByText(/^Every quarter \(QRMP\), from \d{2}-[A-Z][a-z]{2}-\d{4}\.$/)).toBeVisible();
  await page.getByRole("link", { name: "Change business details" }).click();
  await expect(page.getByLabel("Legal name")).toHaveValue("E2E Traders Private Limited");
  // Last year's band, given at sign-up, is shown here (second tab) and stays editable.
  await page.getByRole("tab", { name: "Turnover and e-invoicing" }).click();
  await expect(
    page.getByRole("group", { name: /^Turnover last financial year/ }).getByRole("radio", { name: "Up to the limit for quarterly filing (QRMP)" }),
  ).toBeChecked();
  await page.getByRole("tab", { name: "Name and address" }).click();
  await page.getByLabel("Trade name (optional)").fill("E2E Traders");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText(/Saved\. Invoices already finalized keep/)).toBeVisible();
  await noSeriousAxeFindings(page);
  const overflow5 = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow5).toBeLessThanOrEqual(0);
  // Back on Business setup, Change on the filing frequency opens its chooser.
  await page.getByRole("link", { name: "Back to Business setup" }).click();
  await expect(page.getByRole("heading", { level: 2, name: "Filing frequency" })).toBeVisible();
  await page.getByRole("link", { name: "Change filing frequency" }).click();
  // The current frequency is already chosen; Save frequency appears only once another one is picked.
  await expect(page.getByRole("radio", { name: "Every quarter (QRMP)" })).toBeChecked();
  await expect(page.getByRole("button", { name: "Save frequency" })).toHaveCount(0);
  await page.getByRole("radio", { name: "Every month" }).check();
  await expect(page.getByRole("button", { name: "Save frequency" })).toBeVisible();
  await noSeriousAxeFindings(page);
  const overflow6 = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow6).toBeLessThanOrEqual(0);
});

test("a wrong check character is caught before sending", async ({ page }, info) => {
  await signUp(page, `e2e-onboard-bad-${info.project.name}-${Date.now()}@example.com`);
  await page.getByLabel("GSTIN").fill("27AAPFU0939F1ZA");
  await expect(page.getByText("GSTIN check character doesn't match; please re-check the number.")).toBeVisible();
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByLabel("GSTIN")).toBeFocused();
  await expect(page.getByRole("heading", { name: "Your business and GST" })).toBeVisible();
});
