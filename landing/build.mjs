// Builds the landing page into landing/dist: index.html from the template and site.config.json, the stylesheet,
// the favicon, the product screenshots and the two self-hosted fonts. No dependencies; the fonts come from web/node_modules (npm ci in web/).
// Usage: node landing/build.mjs   (add --check to also fail on anything third-party in the output)
import { copyFileSync, cpSync, mkdirSync, readFileSync, rmSync, writeFileSync, existsSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const out = join(here, "dist");
const config = JSON.parse(readFileSync(join(here, "site.config.json"), "utf8"));

const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
// A value that is empty or still starts with TODO is not decided yet: it is left off the page entirely (#658).
// Nothing unfilled may ever show to a visitor; --check below also fails if placeholder text reaches the output.
const isTodo = (v) => /^TODO\b/i.test(String(v ?? "").trim()) || !String(v ?? "").trim();
// A real value shows as text, or as a link when it looks like a URL or an email address.
const show = (v, label) => {
  const s = String(v).trim();
  if (/^https?:\/\//.test(s) || s.startsWith("/")) return `<a href="${esc(s)}">${esc(label)}</a>`;
  if (s.includes("@")) return `<a href="mailto:${esc(s)}">${esc(s)}</a>`;
  return esc(s);
};
const legalLinks = [
  isTodo(config.privacy_url) ? "" : show(config.privacy_url, "Privacy policy"),
  isTodo(config.terms_url) ? "" : show(config.terms_url, "Terms of use"),
].filter(Boolean);

const values = {
  signup_url: esc(config.signup_url),
  signin_url: esc(config.signin_url),
  support_contact: isTodo(config.support_contact) ? "" : `Support: ${show(config.support_contact, "Contact support")}`,
  support_question: isTodo(config.support_contact) ? "" : ` Questions before you sign up? Support: ${show(config.support_contact, "Contact support")}`,
  legal_entity: isTodo(config.legal_entity) ? "" : ` · ${esc(config.legal_entity)}`,
  privacy_terms: legalLinks.length ? `<span>${legalLinks.join(" · ")}</span>` : "",
  hosting_line: isTodo(config.hosting_line) ? "" : esc(config.hosting_line),
};

let html = readFileSync(join(here, "index.template.html"), "utf8");
html = html.replace(/\{\{(\w+)\}\}/g, (_, k) => {
  if (!(k in values)) throw new Error(`Unknown placeholder {{${k}}} in the template`);
  return values[k];
});

rmSync(out, { recursive: true, force: true });
mkdirSync(join(out, "fonts"), { recursive: true });
writeFileSync(join(out, "index.html"), html);
copyFileSync(join(here, "styles.css"), join(out, "styles.css"));
copyFileSync(join(here, "favicon.svg"), join(out, "favicon.svg"));
// Screenshots of the product with made-up data (landing/shots/), served at /shots/ on every host.
cpSync(join(here, "shots"), join(out, "shots"), { recursive: true });
const fonts = join(here, "..", "web", "node_modules", "@fontsource-variable");
for (const [pkg, file] of [["geist", "geist-latin-wght-normal.woff2"], ["geist-mono", "geist-mono-latin-wght-normal.woff2"]]) {
  const src = join(fonts, pkg, "files", file);
  if (!existsSync(src)) throw new Error(`Missing ${src}: run npm ci in web/ first`);
  copyFileSync(src, join(out, "fonts", file));
}

if (process.argv.includes("--check")) {
  const problems = [];
  const all = html + readFileSync(join(out, "styles.css"), "utf8");
  if (/<script\b/i.test(html)) problems.push("a script tag");
  if (/https?:\/\/(?!www\.w3\.org\/2000\/svg)/i.test(all)) problems.push("an absolute http(s) URL (third-party fonts, scripts or links)");
  if (/<style\b|\sstyle\s*=|\son[a-z]+\s*=/i.test(html)) problems.push("inline style or event-handler code (the production Content-Security-Policy blocks it)");
  if (/\{\{/.test(html)) problems.push("an unfilled placeholder");
  if (/class="todo"/.test(html)) problems.push("a TODO marker");
  for (const m of html.matchAll(/<img\b[^>]*\bsrc="([^"]+)"[^>]*>/gi)) {
    if (!existsSync(join(out, m[1]))) problems.push(`a picture that is not in the build (${m[1]})`);
    if (!/\balt="[^"]+"/.test(m[0])) problems.push(`a picture with no description (${m[1]})`);
  }
  // Heading levels must not skip (axe "heading-order"), and the skip link says what the app's says.
  const levels = [...html.matchAll(/<h([1-6])\b/gi)].map((m) => Number(m[1]));
  if (levels[0] !== 1 || levels.slice(1).some((l, i) => l - levels[i] > 1)) problems.push("heading levels that skip (e.g. h2 followed by h4)");
  if (!html.includes(">Skip to main content</a>")) problems.push('a skip link that does not read "Skip to main content" (the app uses the same words)');
  if (!/<details class="menu">[\s\S]*href="#pricing"/.test(html)) problems.push("no phone menu with the section links");
  if (problems.length) {
    console.error("landing check failed: " + problems.join("; "));
    process.exit(1);
  }
  console.log("landing check passed: no scripts, no third-party URLs, no unfilled placeholders, no TODO text");
}
console.log(`landing built into ${out}`);
