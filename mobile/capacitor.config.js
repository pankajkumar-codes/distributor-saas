import { readFileSync } from "node:fs";

// The Android app is the web app (web/) in an Android WebView. It has no screens, data or API of its own.
//
// Two targets, chosen with CAP_TARGET when running `npx cap sync android`:
//
//   prod (default)  The built web app (web/dist) is packed inside the app. The WebView serves it as
//                   https://<webHost>, the same origin as the web app, so the API's origin check (APP_ORIGIN) and
//                   its SameSite=Strict refresh cookie on api.<domain> work exactly as they do in a browser. No
//                   backend change. The web app must be built with VITE_API_ORIGIN=https://api.<domain>.
//
//   demo            The app opens the local demo (./demo.sh) at http://localhost:5173 on the computer, reached from
//                   an emulator or a USB phone through `adb reverse tcp:5173 tcp:5173`. Plain http is allowed in
//                   this target only. Never ship a demo build.
// Plain JavaScript, not TypeScript: the Capacitor CLI would need TypeScript installed just to read a .ts config.
/** @type {{ appId: string, appName: string, webHost: string }} */
const app = JSON.parse(readFileSync(new URL("./app.config.json", import.meta.url), "utf8"));
const demo = process.env.CAP_TARGET === "demo";

/** @type {import("@capacitor/cli").CapacitorConfig} */
const config = {
  appId: app.appId,
  appName: app.appName,
  webDir: "../web/dist",
  loggingBehavior: demo ? "debug" : "none",
  android: {
    allowMixedContent: false,
    webContentsDebuggingEnabled: demo,
  },
  server: demo
    ? { url: "http://localhost:5173", cleartext: true }
    : {
        androidScheme: "https",
        hostname: app.webHost,
        // Links to any other host (the GST portal, signed file links, mailto:) open outside the app.
      },
};

export default config;
