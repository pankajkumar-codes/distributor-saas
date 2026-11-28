// No source maps in the production build (#516): a .map file, or a sourceMappingURL comment pointing at one, would
// publish the whole front-end source. `npm run build` runs this after `vite build`, so the deploy workflow's build does
// too, and the CI web job runs it after its own build. Usage: node scripts/check-no-sourcemaps.mjs [dist directory]
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";

const dist = process.argv[2] ?? fileURLToPath(new URL("../dist", import.meta.url));
const found = [];
let scripts = 0;

function walk(dir) {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) walk(path);
    else if (name.endsWith(".map")) found.push(`${relative(dist, path)}: a source map file`);
    else if (/\.(m?js|css|html)$/.test(name)) {
      if (/\.m?js$/.test(name)) scripts += 1;
      if (/[#@]\s*sourceMappingURL=/.test(readFileSync(path, "utf8")))
        found.push(`${relative(dist, path)}: points at a source map (sourceMappingURL)`);
    }
  }
}

try {
  walk(dist);
} catch (e) {
  console.error(`check-no-sourcemaps: cannot read ${dist}: ${e.message}. Run vite build first.`);
  process.exit(1);
}
// An empty or half-written dist would pass a check that finds nothing, so it must look like a real build first.
if (!existsSync(join(dist, "index.html")) || scripts === 0) {
  console.error(`check-no-sourcemaps: ${dist} has no index.html or no .js file, so it isn't a build. Run vite build first.`);
  process.exit(1);
}
if (found.length) {
  console.error("Source maps must not ship in the production build (#516):\n  " + found.join("\n  "));
  console.error("Remove build.sourcemap from vite.config.ts.");
  process.exit(1);
}
console.log(`no source maps in dist (${scripts} .js files checked)`);
