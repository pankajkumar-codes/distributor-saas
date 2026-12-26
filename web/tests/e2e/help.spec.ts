import { expect, test } from "@playwright/test";

import { createBusiness, noSeriousAxeFindings, signUp } from "./helpers";

// Help inside the app (#615): one link in the top bar of every signed-in screen, the same page on a laptop and a phone
// (and so in the Android app, which is this web build), and a link under the signed-out card.
test("Help is one press away on every screen, at both sizes", async ({ page }, info) => {
  await page.goto("/signin");
  await page.getByRole("link", { name: "Help" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Help" })).toBeVisible();
  await expect(page.getByRole("heading", { level: 2, name: "How filing day works" })).toBeVisible();

  await signUp(page, `e2e-help-${info.project.name}-${Date.now()}@example.com`);
  await createBusiness(page);
  for (const where of ["filing", "uploads", "settings"]) {
    await page.goto(page.url().replace(/\/b\/([^/]+)\/.*$/, `/b/$1/${where}`));
    await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
    await expect(page.getByRole("banner").getByRole("link", { name: "Help" })).toBeVisible();
  }
  await page.getByRole("banner").getByRole("link", { name: "Help" }).click();
  await expect(page).toHaveURL(/\/b\/[^/]+\/help$/);
  await expect(page.getByRole("heading", { level: 1, name: "Help" })).toBeVisible();

  // The shipped switches: Amazon is on (#630), so its "can't" entry is gone. Other entries follow their switches (#715).
  await expect(page.getByText("Why can't my Amazon report go into my return?")).toHaveCount(0);
  await page.getByText("Does Kartaa file my return for me?").click();
  await expect(page.getByText(/You upload it and file the return on the GST portal yourself/)).toBeVisible();

  // An answer's link opens the screen it names.
  await page.getByRole("link", { name: "Open Your GST filing" }).first().click();
  await expect(page).toHaveURL(/\/filing$/);
  await page.goBack();

  await noSeriousAxeFindings(page);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});

// Support requests inside Kartaa (#812): from Help, pick the problem, read the answers we have, then write; the request
// and its status show in the app. The same steps at phone and laptop size.
test("A customer raises a support request from Help and follows it, at both sizes", async ({ page }, info) => {
  await signUp(page, `e2e-sr-${info.project.name}-${Date.now()}@example.com`);
  await createBusiness(page);
  await page.goto(page.url().replace(/\/b\/([^/]+)\/.*$/, "/b/$1/help"));
  await page.getByRole("navigation", { name: "On this page" }).getByRole("link", { name: "Get help with a problem" }).click();
  await expect(page).toHaveURL(/\/help\/requests\/new$/);

  await page.getByRole("button", { name: /Creating or sending an invoice/ }).click();
  await expect(page.getByRole("heading", { name: "These may answer it" })).toBeVisible();
  await noSeriousAxeFindings(page);
  await page.getByRole("button", { name: "I still need help" }).click();
  await page.getByLabel("In a few words").fill("Finalise shows an error");
  await page.getByLabel(/What were you trying to do/).fill("I pressed Finalise on a practice invoice and saw an error.");
  await page.getByRole("button", { name: "Send to Kartaa support" }).click();

  await expect(page.getByRole("heading", { level: 1, name: "Finalise shows an error" })).toBeVisible();
  await expect(page.getByText("Waiting for Kartaa support")).toBeVisible();
  await expect(page.getByText("Sent. We'll reply here and email you.")).toBeVisible();
  await noSeriousAxeFindings(page);
  let overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow).toBeLessThanOrEqual(0);

  await page.getByRole("button", { name: "Mark as solved" }).click();
  // Solved (#844): a banner at the top with Reopen beside it; the message box greyed out until it is reopened
  const banner = page.getByLabel("This request is solved");
  await expect(banner).toBeVisible();
  await expect(page.getByLabel("Reopen the request to write a message")).toBeDisabled();
  await expect(page.getByText("Sent. We'll reply here and email you.")).toHaveCount(0);
  await noSeriousAxeFindings(page);
  await banner.getByRole("button", { name: "Reopen" }).click();
  await expect(page.getByLabel("Add a message")).toBeFocused();
  await expect(page.getByText("Waiting for Kartaa support")).toBeVisible();
  await page.getByRole("link", { name: "Your support requests" }).click();
  await expect(page.getByRole("link", { name: /Finalise shows an error/ })).toBeVisible();
  overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});
