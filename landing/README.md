# Kartaa landing page

A static page, separate from the app bundle. For the test launch it is served with the app from S3 + CloudFront at `https://www.kartaa.co.in` (D-148, #745, `docs/RUNBOOK.md`); not deployed yet.

- `index.template.html` and `styles.css`: the page, in Look C (#685, D-153): grid paper, teal, Fraunces headings, and motion that shows what the product does. Light only; phone and desktop layouts. No third-party fonts, scripts or analytics, no tenant data.
- `site.js`: the page's one script, our own file on the same origin. It runs the three-step demo, leans the hero scene toward the mouse and keeps the two "Pause motion" boxes in step. Its one network call is the cookie-free visit count to our own API (`/api/v1/auth/visit`, D-196: page and sending site only), and it passes campaign tags and the sending site on to the Sign up links (D-193). It stores nothing. Without it the page still reads in full (all three demo panels show).
- Motion rules: every moving element has the class `mo`; "Pause motion" stops them all (WCAG 2.2.2, anything that moves for more than 5 seconds); `prefers-reduced-motion: reduce` turns all motion off and leaves every element in its finished state.
- Claims: the page says only what is switched on in production. `invoice_issuing` in `site.config.json` follows the production switch for issuing numbered invoices (`sales.finalize.enabled` / `.live`). It is `"on"` since 2026-12-14 (D-154, #690), which prints the issuing wording; `"off"` prints the draft wording, and is set only in the same change that switches issuing off. The two wordings are in `build.mjs` (`wording`). The hero drawing (#761) follows the same rule: it shows GSTR-2B as a check on purchase bills, and the GSTR-9 worksheet, because `purchases.gstr2b.enabled` and `filing.gstr9.enabled` are on in production, so redraw it (and the sign-in one, `FlowScene` in `web/src/kit/AuthPage.tsx`) if either is switched off. No prices, no GST rate, no "ready to upload", no user counts, quotes or logos.
- Three ways in (#818, D-191): GST returns, invoices, or both get equal space and none leads. The three cards open sign-up with that choice picked (`?start=gst`, `invoices`, `both`). The hero drawing has a second copy beside the sign-in form (`FlowScene` in `web/src/kit/AuthPage.tsx`): change both together. No planned price is shown; the price line is the same everywhere.
- `site.config.json`: the one place for sign-up and sign-in addresses and every placeholder (support contact, legal entity, privacy and terms links, hosting wording). An empty value is left off the page; the build check fails if TODO text reaches the page (#658). `privacy_url` and `terms_url` point to the app's `/privacy` and `/terms` pages and `legal_entity` names who runs Kartaa (#718, `docs/LEGAL_PAGES.md`); the build check fails without them.
- `shots/`: three screenshots of the product with made-up data. The Look C page does not show them (it draws the demo instead); they are still built and served at `/shots/` so nothing that links to them breaks. Removing them is a separate clean-up.
- `build.mjs`: `node landing/build.mjs --check` writes `landing/dist/` (ignored by git) and fails if the output has any script other than `site.js`, an inline script, style or event handler, a third-party URL, an unfilled placeholder, invoice issuing wording while `invoice_issuing` is off, a price or a percentage, no pause control, or a picture that is missing or has no description. The three fonts (Geist, Geist Mono, Fraunces) are copied from `web/node_modules` (run `npm ci` in `web/` first).

Sign up and Sign in go to `/signup` and `/signin` on the same host. If the page is hosted apart from the app, set the full app address in `site.config.json`.

Locally, `http://localhost:5173/` shows this page: the Vite dev and preview servers (`web/vite.config.ts`) and the demo's nginx (`demo/nginx.conf`) serve the built page at `/` for a visitor with no session, and the app for someone signed in (a plain `kartaa_in` cookie the app sets, `web/src/auth/session.ts`). This is for trying the product by hand; hosting the page for real is a separate step.

## Production routing

One CloudFront distribution (D-148) serves both the landing page and the app from the same private web bucket in Mumbai (static files only; no new service, no new data location). `infra/modules/cdn/viewer_request.js` decides the file for each path before the cache lookup:

| Path | File |
| --- | --- |
| `/`, visitor (no `kartaa_in=1` cookie) | `_landing/index.html` (this site) |
| `/`, signed in (`kartaa_in=1`) | `index.html` (the app, which sends the person to their home) |
| `/styles.css`, `/site.js`, `/fonts/*`, `/shots/*` | `_landing/styles.css`, `_landing/site.js`, `_landing/fonts/*`, `_landing/shots/*` |
| `/signin`, `/signup`, `/b/...` and other routes | `index.html` (the app) |
| `/assets/*`, `/favicon.svg` | the app's own files |
| any path on `kartaa.co.in` (no www) or the cloudfront.net name | a 301 to the same path on `www.kartaa.co.in` |

The Sign in and Sign up buttons on the page link to `/signin` and `/signup`. The deploy workflow builds this site (`node landing/build.mjs --check`) and syncs it to `_landing/` in the bucket with `no-cache`, so a person who just signed in and types the address again gets the app, not a cached landing page. The `kartaa_in` cookie holds no identity or token and grants nothing; it only picks which static page is returned (the app checks the real session itself). The production Content-Security-Policy (`default-src 'self'`) blocks inline styles and inline scripts, so `--check` rejects them; a script file on the same origin is allowed by it, and `site.js` is the only one. The script changes the hero's tilt through the element's style object, which that policy allows. `node infra/modules/cdn/routing.test.mjs` runs the routing function on sample requests. Not yet tried on a real distribution: nothing is deployed.
