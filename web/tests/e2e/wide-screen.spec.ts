import { expect, test } from "@playwright/test";

import { createBusiness, signUp } from "./helpers";

// #785: on a wide or zoomed-out screen every page sits in the middle of the space beside the sidebar, and the top bar lines
// up with it. Zooming out to 50% on a 1920 px screen is a 3840 px page.
test("pages stay centred and line up with the top bar on wide and zoomed-out screens", async ({ page }, info) => {
  test.skip(info.project.name.startsWith("phone"), "phones have no sidebar");
  await signUp(page, `e2e-wide-${Date.now()}@example.com`);
  await createBusiness(page);
  const base = page.url().match(/^.*\/b\/[0-9a-f-]{36}/)![0];
  for (const path of ["invoices/new", "products", "settings", "home"]) {
    await page.goto(`${base}/${path}`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    for (const width of [1280, 1536, 1920, 2400, 3840]) {
      await page.setViewportSize({ width, height: 900 });
      const at = await page.evaluate(() => {
        const inner = (e: Element) => {
          const r = e.getBoundingClientRect();
          const s = getComputedStyle(e);
          return { left: r.left + parseFloat(s.paddingLeft), right: r.right - parseFloat(s.paddingRight), width: r.width };
        };
        return {
          side: document.querySelector(".side")!.getBoundingClientRect().right,
          end: document.documentElement.clientWidth,
          page: inner(document.querySelector("main")!),
          top: inner(document.querySelector(".top-app")!),
          sideways: document.documentElement.scrollWidth - document.documentElement.clientWidth,
        };
      });
      const where = `${path} at ${width}px`;
      expect(Math.abs(at.page.left - at.side - (at.end - at.page.right)), `${where}: equal gaps`).toBeLessThanOrEqual(1);
      expect(Math.abs(at.page.left - at.top.left), `${where}: top bar, left`).toBeLessThanOrEqual(1);
      expect(Math.abs(at.page.right - at.top.right), `${where}: top bar, right`).toBeLessThanOrEqual(1);
      expect(at.page.width, `${where}: widest size`).toBeLessThanOrEqual(1440);
      expect(at.sideways, `${where}: no sideways scroll`).toBeLessThanOrEqual(0);
    }
  }
});
