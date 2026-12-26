import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

import { createBusiness, signUp } from "./helpers";
import { screens, seed } from "./screens";

// Accessibility sweep: every signed-in screen of the app, with real data in it (customers, products, an issued invoice,
// a credit note and a debit note by amount, a draft and the returns they fill), checked with axe at both sizes. A
// serious or critical finding fails the test; moderate and minor ones are printed for the report. Practice documents are
// enough here: the live flow is gst-live-documents.spec.ts.

test("every screen passes axe with data in it", async ({ page }, info) => {
  test.setTimeout(300_000);
  await signUp(page, `e2e-a11y-${info.project.name}-${Date.now()}@example.com`);
  await createBusiness(page);
  const businessId = page.url().match(/\/b\/([0-9a-f-]{36})\//)![1];
  const s = await seed(page, businessId);
  const serious: string[] = [];
  const lesser: string[] = [];
  for (const [name, path] of screens(businessId, s)) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
    await expect(page.getByText("Loading…")).toHaveCount(0, { timeout: 10_000 });
    await expect(page.getByText("Something went wrong on our side"), `${name} failed to load`).toHaveCount(0);
    const { violations } = await new AxeBuilder({ page }).analyze();
    for (const v of violations) {
      const where = v.nodes.slice(0, 2).map((n) => n.target.join(" ")).join(" | ");
      (v.impact === "serious" || v.impact === "critical" ? serious : lesser).push(`${name}: [${v.impact}] ${v.id}: ${v.help} (${where})`);
    }
  }
  if (lesser.length) console.log(`moderate/minor axe findings (${info.project.name}):\n${lesser.join("\n")}`);
  expect(serious).toEqual([]);
});
