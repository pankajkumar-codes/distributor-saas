import { expect, test } from "@playwright/test";

// #805: what Chrome needs to offer "Install app" on a phone: a manifest with a name, start_url, standalone display
// and 192/512 px icons, linked from both the landing page and the app, and a service worker with a fetch handler.
// The worker may store only offline.html, never a page, a script or an API answer.
test.use({ serviceWorkers: "allow" });

test("the manifest and its icons are complete and linked from the landing page and the app", async ({ page }) => {
  const res = await page.request.get("/manifest.webmanifest");
  expect(res.ok()).toBe(true);
  const manifest = await res.json();
  expect(manifest).toMatchObject({ name: "Kartaa", short_name: "Kartaa", start_url: "/", scope: "/", display: "standalone" });
  const sizes = manifest.icons.map((i: { sizes: string; purpose: string }) => `${i.sizes} ${i.purpose}`);
  expect(sizes).toEqual(expect.arrayContaining(["192x192 any", "512x512 any", "512x512 maskable"]));
  for (const icon of manifest.icons) {
    const png = await page.request.get(icon.src);
    expect(png.ok(), icon.src).toBe(true);
    expect(png.headers()["content-type"]).toContain("image/png");
  }
  for (const path of ["/", "/signin"]) {
    await page.goto(path);
    await expect(page.locator('link[rel="manifest"]')).toHaveAttribute("href", "/manifest.webmanifest");
    await expect(page.locator('meta[name="theme-color"]')).toHaveAttribute("content", "#0F5F57");
  }
});

test("the app registers the worker, which caches only the offline page and shows it when offline", async ({ page, context }) => {
  await page.goto("/signin");
  const scope = await page.evaluate(async () => (await navigator.serviceWorker.ready).scope);
  expect(scope).toBe("http://localhost:5173/");
  await page.reload(); // now controlled by the worker
  await expect(page.getByRole("heading", { name: /sign in/i })).toBeVisible();
  expect(await page.evaluate(() => navigator.serviceWorker.controller !== null)).toBe(true);

  const cached = await page.evaluate(async () => {
    const urls: string[] = [];
    for (const name of await caches.keys()) for (const req of await (await caches.open(name)).keys()) urls.push(new URL(req.url).pathname);
    return urls;
  });
  expect(cached).toEqual(["/offline.html"]);

  await context.setOffline(true);
  await page.goto("/signin").catch(() => undefined);
  await expect(page.getByRole("heading", { name: "You're offline" })).toBeVisible();
  await context.setOffline(false);
  await page.goto("/signin");
  await expect(page.getByRole("heading", { name: /sign in/i })).toBeVisible();
});
