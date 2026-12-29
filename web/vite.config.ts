/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { execFileSync } from "node:child_process";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import type { IncomingMessage, ServerResponse } from "node:http";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig, type Connect, type Plugin } from "vite";

// The API answers the refresh-cookie routes only for its own origin; locally that is
// http://localhost:5173 (`_LOCAL_ORIGINS` in api_auth.py), so dev and preview both serve
// here and proxy /api to `make run-api` on :8000.
// The demo containers set API_URL (http://api:8000); everyone else uses the local API.
const api = { "/api": process.env.API_URL ?? "http://localhost:8000" };

const here = dirname(fileURLToPath(import.meta.url));
const landing = resolve(here, "..", "landing");
// The support contact shown on the app's Help page (#615) is the landing page's own `support_contact`, so it changes in
// one place. Read at build time; a build without landing/ next to web/ fails here rather than ship no contact.
const supportContact: string = JSON.parse(readFileSync(join(landing, "site.config.json"), "utf8")).support_contact ?? "";
const TYPES: Record<string, string> = { ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".woff2": "font/woff2", ".png": "image/png" };

/**
 * Local development and preview only: show the Kartaa landing page (landing/, a separate static site) at "/" for a
 * visitor with no session, so http://localhost:5173/ opens it. Its Sign in and Sign up buttons go to /signin and /signup
 * in the app. A person who is signed in carries the `kartaa_in` hint cookie (set by the app, see auth/session.ts) and
 * gets the app at "/", which sends them to their home. The page's own stylesheet, script, fonts and screenshots are served from the same
 * build. Production hosting of the landing page is separate and not set up here. The demo's nginx does the same job.
 */
function landingAtRoot(): Plugin {
  const dist = join(landing, "dist");
  const build = () => {
    // Rebuilt every time the server starts, so an edit to landing/site.config.json shows after a restart.
    try {
      execFileSync(process.execPath, [join(landing, "build.mjs")], { stdio: "pipe" });
    } catch (e) {
      console.warn("The landing page could not be built, so / shows the app instead:", (e as Error).message);
    }
  };
  const serve: Connect.NextHandleFunction = (req: IncomingMessage, res: ServerResponse, next) => {
    if ((req.method !== "GET" && req.method !== "HEAD") || !req.url) return next();
    const path = req.url.split("?")[0];
    let file: string | null = null;
    if (path === "/") {
      if (/(^|;\s*)kartaa_in=1(;|$)/.test(req.headers.cookie ?? "")) return next();
      file = "index.html";
    } else if (path === "/styles.css" || path === "/site.js") file = path.slice(1);
    else if (/^\/fonts\/[\w.-]+\.woff2$/.test(path) || /^\/shots\/[\w.-]+\.png$/.test(path)) file = path.slice(1);
    if (!file || !existsSync(join(dist, file))) return next();
    res.setHeader("Content-Type", TYPES[file.slice(file.lastIndexOf("."))] ?? "application/octet-stream");
    res.setHeader("Cache-Control", "no-cache");
    res.end(req.method === "HEAD" ? undefined : readFileSync(join(dist, file)));
  };
  return {
    name: "kartaa-landing-at-root",
    configureServer(server) {
      if (process.env.VITEST) return; // unit tests never need the landing page
      build();
      server.middlewares.use(serve);
    },
    configurePreviewServer(server) {
      build();
      server.middlewares.use(serve);
    },
  };
}

/**
 * What pdf.js (#950) loads by name while it draws a PDF: its worker, the standard fonts, and the picture decoders that need
 * no WebAssembly, which the site's security policy doesn't allow. Served from our own origin under /pdf-<version>/, so an
 * upgrade is a new address and the deploy's long caching is safe.
 */
function pdfFiles(): Plugin {
  const from = join(here, "node_modules", "pdfjs-dist");
  const at = `pdf-${JSON.parse(readFileSync(join(from, "package.json"), "utf8")).version}`;
  const files = new Map<string, string>([["pdf.worker.js", join(from, "legacy", "build", "pdf.worker.min.mjs")]]);
  for (const name of readdirSync(join(from, "wasm")).filter((n) => /_nowasm_fallback\.js$|^LICENSE/.test(n))) files.set(name, join(from, "wasm", name));
  for (const dir of ["standard_fonts", "cmaps"]) for (const name of readdirSync(join(from, dir))) files.set(name, join(from, dir, name));
  files.set("LICENSE", join(from, "LICENSE"));
  return {
    name: "kartaa-pdf-files",
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const path = files.get(req.url?.startsWith(`/${at}/`) ? req.url.slice(at.length + 2).split("?")[0] : "");
        if (!path) return next();
        res.setHeader("Content-Type", path.endsWith("js") ? "text/javascript; charset=utf-8" : "application/octet-stream");
        res.end(readFileSync(path));
      });
    },
    generateBundle() {
      for (const [name, path] of files) this.emitFile({ type: "asset", fileName: `${at}/${name}`, source: readFileSync(path) });
    },
  };
}

export default defineConfig({
  plugins: [react(), landingAtRoot(), pdfFiles()],
  define: { __SUPPORT_CONTACT__: JSON.stringify(supportContact), __TEAM_SITE__: "false" }, // vite.team.config.ts builds the other site
  // No data: URIs: the CDN's CSP (default-src 'self') would block an inlined font subset.
  // No source maps in production (#516): scripts/check-no-sourcemaps.mjs fails the build if any appear.
  build: {
    assetsInlineLimit: 0,
    sourcemap: false,
    // pdf.js keeps a name of its own, so check-no-placeholders.mjs can tell the library's text from ours.
    rollupOptions: { output: { chunkFileNames: (c) => `assets/${c.facadeModuleId?.includes("/pdfjs-dist/") ? "vendor-pdfjs" : "[name]"}-[hash].js` } },
  },
  server: { port: 5173, strictPort: true, proxy: api },
  preview: { port: 5173, strictPort: true, proxy: api },
  test: {
    environment: "jsdom",
    include: ["tests/unit/**/*.test.{ts,tsx}"],
    setupFiles: ["tests/unit/setup.ts"],
    testTimeout: 15_000, // a busy runner needs room; a passing test still finishes at once
  },
});
