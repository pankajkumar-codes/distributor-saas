// The company's own area is internal (D-187): nothing in the files customers download may name it, and its own pages must
// ask search engines to stay away. Runs at the end of `npm run build`. Usage: node scripts/check-team-separate.mjs
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const web = join(dirname(fileURLToPath(import.meta.url)), "..");
const FORBIDDEN = [/\/api\/v1\/staff\b/, /\bteam\.kartaa\b/, /totp-recovery/, /Needs a reply/, /[`"']\/api\/v1\/support\/requests/, /Remove two-step sign-in/, /Kartaa team/, /Back to team site/, /team account/, /Copy emails for a service notice/, /Copy emails for tips and offers/];

const files = (dir) => readdirSync(dir).flatMap((n) => (statSync(join(dir, n)).isDirectory() ? files(join(dir, n)) : [join(dir, n)]));

const problems = [];
for (const file of files(join(web, "dist")).filter((f) => /\.(js|css|html|txt|webmanifest)$/.test(f))) {
  const text = readFileSync(file, "utf8");
  for (const word of FORBIDDEN) if (word.test(text)) problems.push(`${file}: ${word}`);
}
if (!/<meta name="robots" content="noindex/.test(readFileSync(join(web, "dist-team", "index.html"), "utf8"))) problems.push("dist-team/index.html: no noindex");
if (!/^Disallow: \/$/m.test(readFileSync(join(web, "dist-team", "robots.txt"), "utf8"))) problems.push("dist-team/robots.txt: does not refuse everything");
if (problems.length) {
  console.error("check-team-separate:\n  " + problems.join("\n  "));
  process.exit(1);
}
console.log("check-team-separate: the customer build names nothing of the internal area");
