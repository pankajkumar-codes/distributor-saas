// No placeholder text reaches what customers see (#658): a "TODO:" marker, TBD, FIXME, lorem ipsum or an
// example.invalid host in the built web app or landing page fails the build. `npm run build` runs this after
// `vite build`, the CI web job runs it on web/dist and landing/dist, and so does the deploy workflow.
// Usage: node scripts/check-no-placeholders.mjs <dist directory> [more directories...]
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";

// Words a developer leaves for later. Case-sensitive on purpose: "todo" is a normal word in code (a step state).
// TODO must be followed by a colon, a space or the end of a string, so the app's own guard against an unfilled
// value (the regular expression in src/support.ts) is not itself flagged.
export const PATTERNS = [
  [/\bTODO(?=[:\s"'`<]|$)/m, "TODO"],
  [/\bTBD\b/, "TBD"],
  [/\bFIXME\b/, "FIXME"],
  [/\blorem ipsum\b/i, "lorem ipsum"],
  [/\bexample\.invalid\b/, "example.invalid host"],
];

export function findPlaceholders(text) {
  return PATTERNS.filter(([re]) => re.test(text)).map(([re, name]) => {
    const i = text.search(re);
    return `${name} near "${text.slice(Math.max(0, i - 40), i + 50).replace(/\s+/g, " ")}"`;
  });
}

// pdf.js (#950, named in vite.config.ts) writes its makers' own notes to the browser console, never on a page.
const LIBRARY = /^vendor-pdfjs-[\w-]+\.js$/;

function walk(dir, root, found) {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) walk(path, root, found);
    else if (!LIBRARY.test(name) && /\.(m?js|html|json|txt|webmanifest)$/.test(name))
      for (const hit of findPlaceholders(readFileSync(path, "utf8"))) found.push(`${relative(root, path)}: ${hit}`);
  }
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const dirs = process.argv.slice(2);
  if (!dirs.length) dirs.push(fileURLToPath(new URL("../dist", import.meta.url)));
  const found = [];
  for (const d of dirs) {
    try {
      walk(d, d, found);
    } catch (e) {
      console.error(`check-no-placeholders: cannot read ${d}: ${e.message}. Build it first.`);
      process.exit(1);
    }
  }
  if (found.length) {
    console.error("check-no-placeholders: placeholder text would show to customers:\n  " + found.join("\n  "));
    process.exit(1);
  }
  console.log(`check-no-placeholders: no placeholder text in ${dirs.join(", ")}`);
}
