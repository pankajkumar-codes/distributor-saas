import react from "@vitejs/plugin-react";
import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

// The company's own area (D-187): the same components, a separate set of pages and a separate build, published to its own
// address. Locally: npm run dev:team, http://localhost:5174, the only local origin the API lets company accounts sign in
// from (`TEAM` in app/src/app/modules/identity/sites.py).
const here = dirname(fileURLToPath(import.meta.url));
const supportContact: string = JSON.parse(readFileSync(resolve(here, "..", "landing", "site.config.json"), "utf8")).support_contact ?? "";
const api = { "/api": process.env.API_URL ?? "http://localhost:8000" };

export default defineConfig({
  root: join(here, "team"),
  plugins: [react()],
  define: { __SUPPORT_CONTACT__: JSON.stringify(supportContact), __TEAM_SITE__: "true" },
  build: {
    // As vite.config.ts. Preview is never offered here (#950), so pdf.js's own files are not published on this site.
    outDir: join(here, "dist-team"),
    emptyOutDir: true,
    assetsInlineLimit: 0,
    sourcemap: false,
    rollupOptions: { output: { chunkFileNames: (c) => `assets/${c.facadeModuleId?.includes("/pdfjs-dist/") ? "vendor-pdfjs" : "[name]"}-[hash].js` } },
  },
  server: { port: 5174, strictPort: true, proxy: api, fs: { allow: [here] } },
  preview: { port: 5174, strictPort: true, proxy: api },
});
