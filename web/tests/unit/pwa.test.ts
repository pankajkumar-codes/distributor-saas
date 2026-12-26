import { describe, expect, it } from "vitest";

import { shouldRegister } from "../../src/pwa";

// #805: the install-as-app worker is registered only in a production build, where the browser has service workers,
// and never inside the Android app (D-132).
describe("shouldRegister", () => {
  const base = { prod: true, hasServiceWorker: true, inAndroidApp: false };
  it("registers in a production build in a browser", () => expect(shouldRegister(base)).toBe(true));
  it("not in development", () => expect(shouldRegister({ ...base, prod: false })).toBe(false));
  it("not without service worker support", () => expect(shouldRegister({ ...base, hasServiceWorker: false })).toBe(false));
  it("not inside the Android app", () => expect(shouldRegister({ ...base, inAndroidApp: true })).toBe(false));
});
