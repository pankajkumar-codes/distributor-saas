// Builds the landing page into landing/dist: index.html from the template and site.config.json, the stylesheet,
// the page's one script (site.js), the favicon, the product screenshots and the three self-hosted fonts.
// No dependencies; the fonts come from web/node_modules (npm ci in web/).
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

// Text that depends on whether issuing numbered invoices is switched on in production (refdata
// `sales.finalize.enabled` and `.live`): [today, launch]. The page may only claim what is switched on, so
// site.config.json says which one to print (`invoice_issuing`: "off" or "on"), and --check below fails if
// issuing words reach the page while it is "off". Wording approved with the claims review of 2026-12-13 (#685); the
// headline, the three choices and the price line are from the plan Pankaj approved on 2026-12-26.
// The launch wording says what is true as shipped (#690 review): a business issues practice invoices until its
// owner turns on live numbering in Settings; only live invoices carry INV/ numbers and count in GSTR-1.
const issuing = config.invoice_issuing === "on";
if (!["on", "off"].includes(config.invoice_issuing)) throw new Error('site.config.json: invoice_issuing must be "on" or "off"');
const wording = {
  t_title: ["Kartaa: GST returns for small businesses", "Kartaa: GST returns and GST invoices for small businesses"],
  t_description: [
    "GST returns for small businesses in India. Bring your sales from Amazon, Flipkart, Meesho or your own invoices, and Kartaa prepares your GST returns for you to review and file.",
    "GST returns, invoices, or both, for small businesses in India. Bring your sales from Amazon, Flipkart, Meesho or your own invoices, or make your invoices in Kartaa. Your GST returns are prepared for you to review and file.",
  ],
  t_hero_eyebrow: ["GST for small businesses in India", "GST for small businesses in India"],
  t_hero_h1: [
    'GST returns now, invoices soon. <span class="hl">Use only <span class="mark-line">what you need<svg aria-hidden="true" viewBox="0 0 300 14" preserveAspectRatio="none"><path d="M4 8c50-8 90 6 140 0s100-6 152 2"/></svg></span>.</span>',
    'GST returns, invoices, or both. <span class="hl">Use only <span class="mark-line">what you need<svg aria-hidden="true" viewBox="0 0 300 14" preserveAspectRatio="none"><path d="M4 8c50-8 90 6 140 0s100-6 152 2"/></svg></span>.</span>',
  ],
  t_hero_sub: [
    "Bring sales from Amazon, Flipkart, Meesho or your own invoices. Your GST returns are prepared for you to review and file.",
    "Bring sales from Amazon, Flipkart, Meesho or your own invoices, or make your invoices in Kartaa. Either way, your GST returns are prepared for you to review and file.",
  ],
  t_choice_invoices: ["Draft invoices with the GST worked out. Issuing opens soon", "Make invoices with the GST worked out"],
  t_choice_both: ["Draft invoices in Kartaa. Issuing opens soon", "Make invoices in Kartaa"],
  t_demo1_tab: ["Draft invoice", "Create invoice"],
  t_demo1_caption: [
    "Pick a customer and products. The GST is worked out in a draft. Issuing opens soon.",
    "Pick a customer and products. The GST is worked out, then you issue the invoice. Shown with live numbering turned on.",
  ],
  t_demo1_label: [
    "Illustration with made-up data: an invoice is filled in, the GST is worked out, and it is saved as a draft",
    "Illustration with made-up data: an invoice is filled in, the GST is worked out, and the invoice is issued with a live number, as it is after you turn on live numbering in Settings",
  ],
  t_demo1_stamp: ["Draft", "INV/26-11/000001"],
  t_demo1_button: ["Save draft", "Issue invoice"],
  t_demo1_done: ["Draft saved", "Live invoice, counted in GSTR-1"],
  t_pillar1_body: [
    "Pick the customer and the products. Kartaa works out the GST from the GSTIN and place of supply and shows a preview. Today it is saved as a draft. Issuing opens soon.",
    "Pick the customer and the products. Kartaa works out the GST from the GSTIN and place of supply, shows a preview, and you issue the invoice. You start with practice invoices and turn on live numbering in Settings when you are ready.",
  ],
  t_pillar1_bullet3: ["Issuing numbered invoices opens soon", "Live invoice numbers once you turn them on"],
  t_invoices_body: [
    "Choose a customer, add products, and the GST is worked out as you go. The preview shows how the invoice will look. Today you can save invoices as drafts. Issuing numbered invoices opens soon. Until then, add your invoices with our Excel template.",
    "Use this if you need invoices for your own customers, and leave it off if you don't. Choose a customer, add products, and the GST is worked out as you go. Check the preview, then issue the invoice. You start with practice invoices. Once you turn on live numbering in Settings, each invoice gets its own number and goes into your sales return (GSTR-1), so you do not type it again.",
  ],
  t_inv_point2_title: ["Preview as you go", "Preview before you issue"],
  t_inv_point2_body: [
    "See how the invoice will look, with every amount, while you build the draft.",
    "See how the invoice will look, with every amount, before you issue it.",
  ],
  t_inv_point3_title: ["Products and customers saved", "A number for every invoice"],
  t_inv_point3_body: [
    "Keep your products and customers in Kartaa and pick them when you make a draft.",
    "After you turn on live numbering, each issued invoice gets its own number, like INV/26-11/000001.",
  ],
  t_inv_point4_title: ["Issuing opens soon", "Straight into your GST return"],
  t_inv_point4_body: [
    "Numbered invoices are not switched on yet. For now, add your invoices with our Excel template.",
    "Invoices issued with live numbers are counted in your sales return (GSTR-1). You do not type them again.",
  ],
  t_how2_body: [
    "Upload your marketplace reports, add your own invoices with our Excel template, and add your purchase bills.",
    "Make invoices in Kartaa, or upload marketplace reports and the invoices you make elsewhere. Do either or both. Add your purchase bills too.",
  ],
  t_faq_invoices: [
    "Partly, for now. You can make draft invoices, see the GST worked out and check the preview. Issuing numbered invoices is not switched on yet and opens soon. Until then, add the invoices you make elsewhere with our Excel template.",
    "Yes. Choose the customer and the products, and Kartaa works out the GST from the GSTIN and place of supply. Check the preview, then issue the invoice. You start with practice invoices, which are not counted in your returns. When you turn on live numbering in Settings, each invoice gets its own number and goes into your sales return (GSTR-1). Live numbering cannot be turned off again.",
  ],
  t_footer_tagline: ["GST returns for small businesses.", "GST returns and GST invoices for small businesses."],
};
for (const [k, pair] of Object.entries(wording)) values[k] = pair[issuing ? 1 : 0];

let html = readFileSync(join(here, "index.template.html"), "utf8");
html = html.replace(/\{\{(\w+)\}\}/g, (_, k) => {
  if (!(k in values)) throw new Error(`Unknown placeholder {{${k}}} in the template`);
  return values[k];
});

rmSync(out, { recursive: true, force: true });
mkdirSync(join(out, "fonts"), { recursive: true });
writeFileSync(join(out, "index.html"), html);
copyFileSync(join(here, "styles.css"), join(out, "styles.css"));
// The page's one script: the demo steps, the hero's tilt and the pause control (#685). Our own file, same origin.
copyFileSync(join(here, "site.js"), join(out, "site.js"));
copyFileSync(join(here, "favicon.svg"), join(out, "favicon.svg"));
// Screenshots of the product with made-up data (landing/shots/), served at /shots/ on every host.
cpSync(join(here, "shots"), join(out, "shots"), { recursive: true });
const fonts = join(here, "..", "web", "node_modules", "@fontsource-variable");
for (const [pkg, file] of [["geist", "geist-latin-wght-normal.woff2"], ["geist-mono", "geist-mono-latin-wght-normal.woff2"], ["fraunces", "fraunces-latin-opsz-normal.woff2"]]) {
  const src = join(fonts, pkg, "files", file);
  if (!existsSync(src)) throw new Error(`Missing ${src}: run npm ci in web/ first`);
  copyFileSync(src, join(out, "fonts", file));
}

if (process.argv.includes("--check")) {
  const problems = [];
  const js = readFileSync(join(out, "site.js"), "utf8");
  const all = html + readFileSync(join(out, "styles.css"), "utf8") + js;
  // Scripts: only our own file, loaded by name from the same origin. No inline script, no second file, nothing
  // third-party (the production Content-Security-Policy, default-src 'self', would block those anyway).
  const scripts = [...html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script\b[^>]*>/gi)];
  if (scripts.length !== 1 || !/^<script src="site\.js" defer>$/.test(scripts[0][0].slice(0, scripts[0][0].indexOf(">") + 1)) || scripts[0][1].trim())
    problems.push('a script other than <script src="site.js" defer></script> (only our own same-origin file may load)');
  if (/\beval\s*\(|new Function\b|innerHTML|document\.write|XMLHttpRequest|sendBeacon|document\.cookie|localStorage|sessionStorage|setAttribute\(\s*["']style/.test(js))
    problems.push("site.js doing more than moving the page (no storage, cookies, eval or injected markup)");
  // D-196: its one network call is the cookie-free visit count, to our own API, and nothing else.
  const calls = [...js.matchAll(/\bfetch\s*\(([^,]*),\s*\{([^}]*)/g)];
  if (calls.length !== (/\bfetch\s*\(/.test(js) ? js.match(/\bfetch\s*\(/g).length : 0) || calls.length > 1 ||
      calls.some((c) => !c[1].includes('"/api/v1/auth/visit"') || !/credentials:\s*"omit"/.test(c[2])))
    problems.push('site.js making a network call other than the cookie-free visit count to /api/v1/auth/visit');
  // #805: the one exception is registering the app's own service worker, /sw.js, and nothing else.
  const registrations = [...js.matchAll(/serviceWorker\.register\(\s*"([^"]*)"/g)].map((m) => m[1]);
  if (/serviceWorker\.register/.test(js) && (registrations.length !== 1 || registrations[0] !== "/sw.js"))
    problems.push('site.js registering a service worker other than "/sw.js"');
  if (!/<link rel="manifest" href="\/manifest\.webmanifest">/.test(html)) problems.push("no web app manifest link (phones then offer no install, #805)");
  // Motion that plays for more than five seconds needs a way to pause it (WCAG 2.2.2), and it must stop for
  // people who ask their device for less motion.
  if (!/<input type="checkbox" data-pause>Pause motion/.test(html)) problems.push("no Pause motion control");
  if (!/prefers-reduced-motion:\s*reduce/.test(readFileSync(join(out, "styles.css"), "utf8")) || !/prefers-reduced-motion/.test(js)) problems.push("no reduced-motion rule in styles.css and site.js");
  // #718: the footer links to the privacy policy and the terms, and names who runs Kartaa.
  if (!/<a href="\/privacy">Privacy policy<\/a>/.test(html) || !/<a href="\/terms">Terms of use<\/a>/.test(html)) problems.push("no Privacy policy or Terms of use link");
  if (isTodo(config.legal_entity)) problems.push("no legal_entity in site.config.json");
  // Legal check (#710): the page says Kartaa makes no e-invoices and is not connected with the marketplaces it names.
  if (!/Does Kartaa make e-invoices\?/.test(html)) problems.push("no e-invoice question");
  if (!/not affiliated with Amazon, Flipkart or Meesho/.test(html)) problems.push("no marketplace non-affiliation line");
  // Claims: nothing about issuing invoices while issuing is switched off; never a price, a GST rate or "ready to upload".
  const text = html.replace(/<[^>]+>/g, " ");
  if (!issuing && /issue the invoice|issue invoice|issued invoice|INV\/\d\d-\d\d\/|gets its own number|before you issue/i.test(text)) problems.push("invoice issuing wording while invoice_issuing is off");
  if (/₹\s?\d{3,}\s*(per|a)\s*(month|quarter)|\b\d{1,2}\s?%|ready to upload/i.test(text)) problems.push("a price, a percentage or 'ready to upload'");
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
  if (!/<details class="menu">[\s\S]*href="#faq"/.test(html)) problems.push("no phone menu with the section links");
  if (problems.length) {
    console.error("landing check failed: " + problems.join("; "));
    process.exit(1);
  }
  console.log("landing check passed: only our own script, no third-party URLs, no unfilled placeholders, no TODO text, pause and reduced-motion present");
}
console.log(`landing built into ${out}`);
