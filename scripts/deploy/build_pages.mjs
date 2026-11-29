// Assembles the Cloudflare Pages upload for the web app and the landing page (D-131):
//
//   node scripts/deploy/build_pages.mjs --api-origin https://api.example.in \
//     --upload-origin https://<bucket>.s3.ap-south-1.amazonaws.com [--canonical-host example.in] [--out build/pages]
//
// Needs web/dist (npm run build in web/) and landing/dist (node landing/build.mjs --check). Writes <out>/ with the
// app at the root, the landing page under _landing/ (the same layout as the CloudFront bucket), a 404.html so Pages
// answers 404 for a missing file instead of the app, and _worker.js (scripts/deploy/pages/worker.template.js with
// the CloudFront routing function and this deploy's origins in it).
import { cpSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "../..");
const ORIGIN = /^https:\/\/[a-z0-9.-]+$/;
const HOST = /^[a-z0-9.-]+$/;

export function workerSource({ apiOrigin, uploadOrigin = "", canonicalHost = "" }) {
  if (!ORIGIN.test(apiOrigin)) throw new Error(`--api-origin must be an https:// origin with no path or port: ${apiOrigin}`);
  if (uploadOrigin && !ORIGIN.test(uploadOrigin)) throw new Error(`--upload-origin must be an https:// origin: ${uploadOrigin}`);
  if (canonicalHost && !HOST.test(canonicalHost)) throw new Error(`--canonical-host must be a bare host name: ${canonicalHost}`);
  const template = readFileSync(join(ROOT, "scripts/deploy/pages/worker.template.js"), "utf8");
  const routing = readFileSync(join(ROOT, "infra/modules/cdn/viewer_request.js"), "utf8");
  for (const mark of ["__CONFIG__", "__ROUTING__"]) {
    if (template.split(mark).length !== 2) throw new Error(`worker.template.js must hold ${mark} exactly once`);
  }
  return template
    .replace("__CONFIG__", JSON.stringify({ apiOrigin, uploadOrigin, canonicalHost }))
    .replace("__ROUTING__", () => routing);
}

const NOT_FOUND = `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Not found</title></head>
<body><p>This page does not exist. <a href="/">Go to the home page</a>.</p></body></html>
`;

export function build({ out, ...config }) {
  const web = join(ROOT, "web/dist");
  const landing = join(ROOT, "landing/dist");
  for (const dir of [web, landing]) if (!existsSync(join(dir, "index.html"))) throw new Error(`${dir}/index.html is missing: build it first`);
  rmSync(out, { recursive: true, force: true });
  mkdirSync(out, { recursive: true });
  cpSync(web, out, { recursive: true });
  cpSync(landing, join(out, "_landing"), { recursive: true });
  writeFileSync(join(out, "404.html"), NOT_FOUND);
  writeFileSync(join(out, "_worker.js"), workerSource(config));
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  const args = Object.fromEntries(
    process.argv.slice(2).reduce((pairs, a, i, all) => (a.startsWith("--") ? [...pairs, [a.slice(2), all[i + 1]]] : pairs), []),
  );
  const out = resolve(args.out || join(ROOT, "build/pages"));
  build({ out, apiOrigin: args["api-origin"], uploadOrigin: args["upload-origin"] || "", canonicalHost: args["canonical-host"] || "" });
  console.log(`Pages files in ${out}`);
}
