import { defineConfig } from "@playwright/test";

// Runs against the built app on :5173 (vite preview, which proxies /api to the API on
// :8000). Start the API first, from the repo root, with PLATFORM_ENV=local so codes go
// to build/mail/outbox.jsonl (LocalFileMailer). CI: the `web-e2e` job.
export default defineConfig({
  testDir: "tests/e2e",
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  // Look C fades cards in (#685). The suite asks for reduced motion, so a check never reads a half-faded page; the
  // specs that test motion itself (landing, look-c-auth) switch it back on with page.emulateMedia.
  use: { baseURL: "http://localhost:5173", trace: "retain-on-failure", contextOptions: { reducedMotion: "reduce" },
    // The app registers /sw.js (#805). Blocked here so every request stays visible to page.route; install.spec.ts
    // allows it to test the worker itself.
    serviceWorkers: "block" },
  projects: [
    { name: "phone-360", use: { browserName: "chromium", viewport: { width: 360, height: 740 }, isMobile: true, hasTouch: true } },
    { name: "desktop-1280", use: { browserName: "chromium", viewport: { width: 1280, height: 800 } } },
  ],
  webServer: {
    command: "npx vite preview",
    url: "http://localhost:5173/signup",
    reuseExistingServer: !process.env.CI,
  },
});
