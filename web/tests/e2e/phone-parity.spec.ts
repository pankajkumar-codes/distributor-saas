import { expect, test, type Page } from "@playwright/test";

import { createBusiness, signUp } from "./helpers";
import { screens, seed } from "./screens";

// Everything on the website is also on the phone (#807). Each signed-in screen, and each of its tabs, is opened at
// computer size and then made phone-sized. It fails when a button, link or box of the computer version is not on the
// phone, when anything sits past the right edge (reachable only by swiping sideways, which nothing on the screen says),
// or when the page itself scrolls sideways.

const COMPUTER = { width: 1366, height: 696 };
const PHONE = { width: 360, height: 740 };

/** What the page shows inside main: its controls by name, and what is past the right edge. */
const look = (page: Page) =>
  page.evaluate(() => {
    const squash = (s: string | null | undefined) => (s ?? "").replace(/\s+/g, " ").trim();
    /** Shown to a person looking at the screen: not hidden, and not one of the 1 px boxes kept for screen readers. */
    const seen = (el: Element) => {
      if (!el.checkVisibility({ visibilityProperty: true })) return false;
      for (let e: Element | null = el; e; e = e.parentElement) {
        const { width, height } = e.getBoundingClientRect();
        if ((width <= 1 || height <= 1) && getComputedStyle(e).overflow === "hidden") return false;
      }
      return true;
    };
    const name = (el: Element) =>
      squash(el.getAttribute("aria-label")) || squash((el as HTMLInputElement).labels?.[0]?.textContent) || squash(el.textContent) || squash(el.getAttribute("title"));
    const main = document.querySelector("main")!;
    const edge = document.documentElement.clientWidth + 1;
    const controls: string[] = [];
    const past: string[] = [];
    for (const el of main.querySelectorAll("a, button, input, select, textarea, summary, [role=tab]")) {
      if (!seen(el) || el.matches(".sort-btn")) continue; // on a phone the "Sort by" box sorts, checked below
      controls.push(`${el.tagName.toLowerCase()} ${name(el)}`);
      if (el.getBoundingClientRect().right > edge) past.push(name(el));
    }
    const words = document.createTreeWalker(main, NodeFilter.SHOW_TEXT);
    while (words.nextNode()) {
      const text = squash(words.currentNode.nodeValue);
      const parent = words.currentNode.parentElement!;
      if (!text || parent.closest("option") || !seen(parent)) continue;
      const range = document.createRange();
      range.selectNodeContents(words.currentNode);
      if (range.getBoundingClientRect().right > edge) past.push(text);
    }
    return {
      controls: [...new Set(controls)],
      past: [...new Set(past)],
      sideways: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      sortable: main.querySelector("th .sort-btn") !== null,
      sortBox: [...main.querySelectorAll(".sort-select select")].some(seen),
    };
  });

/** The same, once two looks in a row agree: a tab just clicked may still show the one before it, or be loading. */
async function settled(page: Page) {
  let before = await look(page);
  for (let i = 0; i < 20; i++) {
    await page.waitForTimeout(100);
    const now = await look(page);
    if (JSON.stringify(now) === JSON.stringify(before)) return now;
    before = now;
  }
  return before;
}

test("every screen has all of its controls on a phone, and nothing past the edge", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop-1280", "it sets both sizes itself, so one run is enough");
  test.setTimeout(300_000);
  await signUp(page, `e2e-parity-${Date.now()}@example.com`);
  await createBusiness(page);
  const businessId = page.url().match(/\/b\/([0-9a-f-]{36})\//)![1];
  const list = screens(businessId, await seed(page, businessId));
  const wrong: string[] = [];
  for (const [name, path] of list) {
    await page.setViewportSize(COMPUTER);
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
    await page.waitForLoadState("networkidle");
    const tabs = page.locator("main [role=tab]");
    const count = await tabs.count();
    for (let i = 0; i < Math.max(count, 1); i++) {
      await page.setViewportSize(COMPUTER);
      if (count) {
        await tabs.nth(i).click();
        await expect(tabs.nth(i)).toHaveAttribute("aria-selected", "true");
        await page.waitForLoadState("networkidle");
      }
      const computer = await settled(page);
      await page.setViewportSize(PHONE);
      const phone = await settled(page);
      const where = count ? `${name}, tab ${i + 1}` : name;
      for (const c of computer.controls) if (!phone.controls.includes(c)) wrong.push(`${where}: not on the phone: ${c}`);
      for (const p of phone.past) wrong.push(`${where}: past the right edge: ${p}`);
      if (phone.sideways > 0) wrong.push(`${where}: the page scrolls ${phone.sideways} px sideways`);
      if (phone.sortable && !phone.sortBox) wrong.push(`${where}: no "Sort by" box in place of the sortable headings`);
    }
  }
  expect(wrong).toEqual([]);
});
