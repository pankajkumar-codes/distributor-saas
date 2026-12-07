// Runs the Cloudflare Pages worker (D-131) on sample requests with a fake ASSETS binding:
//   node scripts/deploy/pages/worker.test.mjs
import { strict as assert } from "node:assert";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { workerSource } from "../build_pages.mjs";

const API = "https://api.example.in";
const UPLOAD = "https://distsaas-prod-objects.s3.ap-south-1.amazonaws.com";

async function load(config) {
  const file = join(mkdtempSync(join(tmpdir(), "pages-worker-")), "_worker.mjs");
  writeFileSync(file, workerSource(config));
  return (await import(pathToFileURL(file).href)).default;
}

// What Pages' asset server does for the paths the worker asks for: a folder path is its index.html, a known
// file is itself, anything else is 404 (the build ships a 404.html, so there is no single-page fallback).
const FILES = new Set(["/", "/_landing/", "/_landing/styles.css", "/_landing/fonts/geist.woff2", "/_landing/shots/home.png", "/assets/index-AbC123.js", "/favicon.svg"]);
const asked = [];
const env = {
  ASSETS: {
    async fetch(req) {
      const path = new URL(req.url).pathname;
      asked.push(path);
      if (path.endsWith("/index.html")) return new Response(null, { status: 308, headers: { Location: path.slice(0, -10) } });
      return FILES.has(path) ? new Response(`file ${path}`, { status: 200, headers: { "Cache-Control": "public, max-age=0, must-revalidate" } }) : new Response("nf", { status: 404 });
    },
  },
};

const worker = await load({ apiOrigin: API, uploadOrigin: UPLOAD, canonicalHost: "example.in" });
const get = (path, cookie, init = {}) =>
  worker.fetch(new Request(`https://example.in${path}`, { ...init, headers: cookie ? { Cookie: cookie } : {} }), env);

// The same path table as the CloudFront function's test (infra/modules/cdn/routing.test.mjs), as Pages paths.
const cases = [
  ["/", "", "/_landing/"],
  ["/", "other=1", "/_landing/"],
  ["/", "kartaa_in=0", "/_landing/"],
  ["/", "theme=dark; kartaa_in=1", "/"],
  ["/index.html", "", "/_landing/"],
  ["/styles.css", "", "/_landing/styles.css"],
  ["/fonts/geist.woff2", "", "/_landing/fonts/geist.woff2"],
  ["/shots/home.png", "", "/_landing/shots/home.png"],
  ["/signin", "", "/"],
  ["/signup", "kartaa_in=1", "/"],
  ["/b/abc/invoices/1", "", "/"],
  ["/assets/index-AbC123.js", "", "/assets/index-AbC123.js"],
  ["/favicon.svg", "", "/favicon.svg"],
];
for (const [path, cookie, want] of cases) {
  asked.length = 0;
  const res = await get(path, cookie);
  assert.deepEqual(asked, [want], `${path} ${cookie}`);
  assert.equal(res.status, 200, path);
  assert.equal(await res.text(), `file ${want}`, path);
}

// Security headers on every answer, the same policy as CloudFront's.
const page = await get("/signin");
assert.equal(
  page.headers.get("Content-Security-Policy"),
  `default-src 'self'; img-src 'self' data: blob:; connect-src 'self' ${API} ${UPLOAD}; frame-ancestors 'none'; base-uri 'none'; form-action 'self' ${UPLOAD}`,
);
assert.equal(page.headers.get("Strict-Transport-Security"), "max-age=31536000");
assert.equal(page.headers.get("X-Content-Type-Options"), "nosniff");
assert.equal(page.headers.get("Referrer-Policy"), "same-origin");
assert.equal(page.headers.get("X-Frame-Options"), "DENY");
assert.equal(page.headers.get("Cache-Control"), "no-cache");

// "/" depends on the hint cookie, so caches must keep the two pages apart and revalidate.
const home = await get("/");
assert.equal(home.headers.get("Vary"), "Cookie");
assert.equal(home.headers.get("Cache-Control"), "no-cache");
assert.equal((await get("/assets/index-AbC123.js")).headers.get("Cache-Control"), "public, max-age=31536000, immutable");
assert.equal((await get("/fonts/geist.woff2")).headers.get("Cache-Control"), "public, max-age=86400");
assert.equal((await get("/shots/home.png")).headers.get("Cache-Control"), "public, max-age=86400");

// A file that is not in this deploy (an old hashed script) is a 404, never the app's HTML.
const gone = await get("/assets/index-Old999.js");
assert.equal(gone.status, 404);
assert.ok(gone.headers.get("Content-Security-Policy"));
assert.equal(gone.headers.get("Cache-Control"), null);

// Writes are refused: the site is static files.
const post = await get("/signin", "", { method: "POST" });
assert.equal(post.status, 405);

// The *.pages.dev name (another site from the API, so sign-in cannot work there) goes to the app's own name.
const other = await worker.fetch(new Request("https://kartaa.pages.dev/signin?next=%2Fb"), env);
assert.equal(other.status, 301);
assert.equal(other.headers.get("Location"), "https://example.in/signin?next=%2Fb");

// Without an upload origin both directives stay at 'self'; without a canonical host any name is served.
const plain = await load({ apiOrigin: API });
const res = await plain.fetch(new Request("https://kartaa.pages.dev/"), env);
assert.equal(res.status, 200);
assert.equal(
  res.headers.get("Content-Security-Policy"),
  `default-src 'self'; img-src 'self' data: blob:; connect-src 'self' ${API}; frame-ancestors 'none'; base-uri 'none'; form-action 'self'`,
);

// Bad origins never reach a deploy.
for (const bad of [{ apiOrigin: "http://api.example.in" }, { apiOrigin: "https://api.example.in/x" }, { apiOrigin: API, uploadOrigin: "https://*.s3.amazonaws.com" }, { apiOrigin: API, canonicalHost: "https://example.in" }]) {
  assert.throws(() => workerSource(bad), /must be/);
}
console.log(`pages worker: ${cases.length} routes and the header, cache, 404, 405, redirect and config checks pass`);
