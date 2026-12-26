import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { refreshSession, resetSessionForTests } from "../../src/auth/session";
import { viaFor } from "../../src/auth/usage";
import { fakeApi } from "./fakeApi";

// How customers open Kartaa (#808, D-184): the refresh says how the app is running.
const REFRESH = "/api/v1/auth/refresh";

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
});
afterEach(() => vi.unstubAllGlobals());

describe("via", () => {
  it("is android_app inside the Android app, installed when opened from an installed icon, else browser", () => {
    expect(viaFor({ inAndroidApp: true, standalone: true })).toBe("android_app");
    expect(viaFor({ inAndroidApp: false, standalone: true })).toBe("installed");
    expect(viaFor({ inAndroidApp: false, standalone: false })).toBe("browser");
  });

  it("goes with every refresh as ?via=, and nothing else about the device is sent", async () => {
    expect(await refreshSession()).toBe("ok");
    const sent = server.sent.find((s) => s.path === REFRESH)!;
    expect(new URL(sent.url).search).toBe("?via=browser");
  });
});
