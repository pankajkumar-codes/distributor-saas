// Runs the CloudFront viewer-request function on sample requests: node infra/modules/cdn/routing.test.mjs
import { readFileSync } from "node:fs";
import { strict as assert } from "node:assert";
import vm from "node:vm";

const code = readFileSync(new URL("./viewer_request.js", import.meta.url), "utf8");
const ctx = {};
vm.runInNewContext(code, ctx);
const route = (uri, cookies = {}) =>
  ctx.handler({ request: { uri, cookies: Object.fromEntries(Object.entries(cookies).map(([k, v]) => [k, { value: v }])) } }).uri;

const cases = [
  ["/", {}, "/_landing/index.html"],
  ["/", { other: "1" }, "/_landing/index.html"],
  ["/", { kartaa_in: "0" }, "/_landing/index.html"],
  ["/", { kartaa_in: "1" }, "/index.html"],
  ["/styles.css", {}, "/_landing/styles.css"],
  ["/site.js", {}, "/_landing/site.js"],
  ["/site.js", { kartaa_in: "1" }, "/_landing/site.js"],
  ["/fonts/geist-latin-wght-normal.woff2", {}, "/_landing/fonts/geist-latin-wght-normal.woff2"],
  ["/shots/home.png", {}, "/_landing/shots/home.png"],
  ["/shots/home.png", { kartaa_in: "1" }, "/_landing/shots/home.png"],
  ["/signin", {}, "/index.html"],
  ["/signup", { kartaa_in: "1" }, "/index.html"],
  ["/b/abc/invoices/1", {}, "/index.html"],
  ["/assets/index-AbC123.js", {}, "/assets/index-AbC123.js"],
  ["/favicon.svg", {}, "/favicon.svg"],
];
for (const [uri, cookies, want] of cases) assert.equal(route(uri, cookies), want, `${uri} ${JSON.stringify(cookies)}`);
// A request with no cookies object at all (CloudFront omits it when there are none) is a visitor.
assert.equal(ctx.handler({ request: { uri: "/" } }).uri, "/_landing/index.html");

// The canonical host (D-148): Terraform replaces this exact line (infra/modules/cdn/main.tf), so it must be there once.
const LINE = "var CANONICAL_HOST = '';";
assert.equal(code.split(LINE).length, 2, "viewer_request.js must hold the CANONICAL_HOST line exactly once");
const canon = {};
vm.runInNewContext(code.replace(LINE, "var CANONICAL_HOST = 'www.kartaa.co.in';"), canon);
const at = (host, uri, querystring) => canon.handler({ request: { uri, headers: host ? { host: { value: host } } : {}, querystring } });
// The canonical name (www, #745) itself is routed as before.
assert.equal(at("www.kartaa.co.in", "/signin").uri, "/index.html");
assert.equal(at("www.kartaa.co.in", "/").uri, "/_landing/index.html");
// The bare domain and the cloudfront.net name go to the canonical name, keeping the path and query.
const bare = at("kartaa.co.in", "/signin", { next: { value: "%2Fb" } });
assert.equal(bare.statusCode, 301);
assert.equal(bare.headers.location.value, "https://www.kartaa.co.in/signin?next=%2Fb");
const multi = at("d123.cloudfront.net", "/", { a: { value: "1", multiValue: [{ value: "1" }, { value: "2" }] }, b: { value: "" } });
assert.equal(multi.headers.location.value, "https://www.kartaa.co.in/?a=1&a=2&b");
// With no canonical host set (no domain yet), nothing is redirected.
assert.equal(ctx.handler({ request: { uri: "/signin", headers: { host: { value: "d123.cloudfront.net" } } } }).uri, "/index.html");
console.log(`routing: ${cases.length + 6} cases pass`);
