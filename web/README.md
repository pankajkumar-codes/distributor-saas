# Web app (LLD-1 §11)

React + TypeScript (Vite), React Router and TanStack Query, per TD-2 and HLD §9. S1 so far:
`/signup` (email and password, then the emailed code), `/signin` (password, then the
authenticator-app code when two-step sign-in is on), `/businesses`, `/onboarding/business`
(M2 step 3: GSTIN or enrolment number, names, turnover band, e-invoicing history, address
and GSTR-1 frequency), `/b/:businessId/home` (M3: greeting, setup checklist, attention list), `/b/:businessId/products` (M8 list: search, status tabs, filters), and `/products/new` and `/products/:productId` (M8 form: create, edit with If-Match, archive, delete if unused; rate history: add a rate from a date, void with a reason, and mark confirmed with CA for owner and admin). `/b/:businessId/products/import` (product file import: upload, server preview per row, confirm, result; the run is in the URL so a reload resumes), `/b/:businessId/customers` (M9 list: search by name or GSTIN, status tabs) and `/customers/new`, `/customers/:customerId` (M9 form: billing and delivery addresses, server-checked GSTIN, edit with If-Match, archive, delete if unused).

The GSTIN hint (`src/format/gstin.ts`) is a port of `business/gstin.py` for as-you-type
feedback only; the server decides. Both test suites read
`app/src/app/modules/business/tests/gstin_cases.json`, so the two can't drift: a change to
the rule changes that file, and both suites must pass on it.

The session (`src/auth/session.ts`, LLD-1 §11.3): the access token lives in memory, and a
reload gets a new one from `/auth/refresh` using the HttpOnly cookie. A 401
`session_invalid` gets one refresh and one retry. Tabs share one refresh under the Web Lock
`auth-refresh` and pass tokens and sign-out on `BroadcastChannel('auth')`.

## Running it

```
make db-up db-migrate run-api      # the API on :8000, codes go to build/mail/outbox.jsonl
cd web && npm ci && npm run dev    # http://localhost:5173, /api proxied to :8000
```

Use `localhost`, not `127.0.0.1`: the API accepts the sign-up verify call only from the
origin `http://localhost:5173` locally.

- `npm test`: Vitest unit tests (`tests/unit`).
- `npm run e2e`: Playwright (`tests/e2e`) against a built app on :5173 and the API on
  :8000; it reads codes from `../build/mail/outbox.jsonl` (`MAIL_OUTBOX` overrides).
- `npm run gen:api`: regenerates `src/api/schema.d.ts` from `app/openapi.json`.

## Dependencies

- Every version in `package.json` is exact (`.npmrc` has `save-exact=true`), and
  `package-lock.json` is committed. `node scripts/check-pins.mjs` fails on a `^`, `~` or
  range, and CI installs with `npm ci`, which refuses a lockfile that doesn't match.
- New versions are at least two weeks old when added, as a buffer against a
  compromised release.
- `@playwright/test` matches the Playwright already in the dev image (1.63.0), so it
  finds the installed Chromium.
- CI runs `npm audit --omit=dev --audit-level=high`: a high or critical advisory in a
  runtime dependency fails the `web` job (RM41-5).
- Install scripts are off in CI (`npm ci --ignore-scripts`). A dependency that needs one
  has to be named in its PR.

**Regenerating the lockfile:** use Node 26, which CI uses and which brings npm 11:

```
npm install --package-lock-only --ignore-scripts
```

npm 10 (bundled with Node 22) crashes while resolving this tree's optional peers
(`Cannot read properties of null (reading 'edgesOut')`). On Node 22, run it as `npx npm@11.6.2 install ...`.
`npm ci` with npm 10 installs from the lockfile without trouble.

## Rules

- **RM-4.1 row 13:** the sign-up flow keeps the email in `history.state`, never in a query
  string such as `?email=`, so it stays out of browser history and CloudFront access logs.
  The sign-in TOTP challenge isn't kept even there: it lives in component memory, so a
  reload starts sign-in again. `tests/unit/signup.test.tsx`, `signin.test.tsx` and the
  Playwright tests check both.
- Tokens live in memory only, never in `localStorage` or `sessionStorage` (LLD-1 §11.3).
  ESLint refuses either global under `src/`.
- `playwright-core` is overridden to 1.65.1 so `@axe-core/playwright` uses the same
  Playwright as `@playwright/test`, not a newer copy.
