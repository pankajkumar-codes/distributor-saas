import { expect, test, type Page } from "@playwright/test";

import { createBusiness, noSeriousAxeFindings, signUp } from "./helpers";

// Every on/off setting asks before it changes (#811, D-185), on a laptop and on a phone. The words and the "sends
// nothing" part are in tests/unit/confirmChange.test.tsx; here the pop-up is opened in a real browser: it fits the
// screen, both buttons can be reached, and going back leaves the setting as it was.

const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const choose = async (page: Page, radio: string) => {
  await page.getByRole("radio", { name: radio, exact: true }).check();
  await button(page, "Save").click();
};
const ASK: [path: string, ask: (page: Page) => Promise<void>, title: string][] = [
  ["settings/round-off", (p) => choose(p, "Round to the nearest rupee"), "Round invoice totals to the nearest rupee?"],
  ["settings/invoicing", (p) => choose(p, "Don't make invoices in Kartaa"), "Turn off invoicing?"],
  ["settings/stock", (p) => choose(p, "Track stock"), "Turn on stock?"],
  ["settings/reminders", (p) => button(p, "Turn off reminder emails").click(), "Turn off reminder emails?"],
  ["settings/tips", (p) => button(p, "Turn on tips and offers").click(), "Turn on tips and offers?"],
  ["settings/security", (p) => button(p, "Turn on two-step sign-in").click(), "Turn on two-step sign-in?"],
  [
    "settings/support",
    async (p) => {
      await p.getByRole("checkbox", { name: "Customers", exact: true }).check();
      await button(p, "Give support read-only access").click();
    },
    "Let our support team view your business?",
  ],
  ["settings/numbering", (p) => button(p, "Turn on live numbering").click(), "Turn on live numbering?"],
  [
    "settings/payments",
    async (p) => {
      await p.getByLabel("Your UPI ID").fill("shop@okhdfc");
      await p.getByLabel("Name the buyer sees when paying").fill("Asha Stores");
      await button(p, "Save UPI details").click();
    },
    "Print a payment QR code on your invoices?",
  ],
  [
    "settings/payments",
    async (p) => {
      await p.getByLabel("Account name").fill("Asha Stores");
      await p.getByLabel("Account number").fill("001234567890");
      await p.getByLabel("IFSC").fill("ABCD0123456");
      await p.getByLabel("Bank name").fill("Test Bank");
      await button(p, "Save bank details").click();
    },
    "Print these bank details on your invoices?",
  ],
  [
    "onboarding/marketplaces",
    async (p) => {
      await p.getByRole("checkbox", { name: "Meesho" }).click();
      await button(p, "Save where you sell").click();
    },
    "Turn on Meesho?",
  ],
];

test("every on/off setting asks first, fits the screen and has a way back", async ({ page }, info) => {
  test.setTimeout(120_000);
  await signUp(page, `e2e-ask-${info.project.name}-${Date.now()}@example.com`);
  await createBusiness(page);
  const id = page.url().match(/\/b\/([0-9a-f-]{36})\//)![1];
  const screen = page.viewportSize()!;
  for (const [path, ask, title] of ASK) {
    await page.goto(`/b/${id}/${path}`);
    await ask(page);
    const box = page.getByRole("dialog", { name: title });
    await expect(box).toBeVisible();
    const at = (await box.boundingBox())!;
    expect(at.x, title).toBeGreaterThanOrEqual(0);
    expect(at.x + at.width, title).toBeLessThanOrEqual(screen.width);
    expect(at.y + at.height, title).toBeLessThanOrEqual(screen.height);
    for (const b of await box.locator(".dlg-actions button").all()) await expect(b, title).toBeInViewport({ ratio: 1 });
    await noSeriousAxeFindings(page);
    await info.attach(title, { body: await page.screenshot(), contentType: "image/png" });
    await box.getByRole("button", { name: "Go back" }).click();
    await expect(box).toHaveCount(0);
  }

  // Nothing above was saved; saying yes saves it, and turning it off asks again.
  await page.goto(`/b/${id}/settings/round-off`);
  await expect(page.getByRole("radio", { name: "Keep exact paise" })).toBeChecked();
  await choose(page, "Round to the nearest rupee");
  await button(page, "Yes, round totals").click();
  await expect(page.getByText("Saved. New invoices round to the nearest rupee.")).toBeVisible();
  await choose(page, "Keep exact paise");
  await button(page, "Yes, stop rounding").click();
  await expect(page.getByText("Saved. New invoices show exact paise.")).toBeVisible();
});
