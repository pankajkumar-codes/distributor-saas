# Help inside the app (#615, D-141)

Static help for a shop owner who is not an accountant. Not the "Ask Kartaa" bot (`docs/ASK_BOT.md`), which is not built.

## Where it is
- `/b/{business}/help`: inside the app shell. Answers link to the screens they name.
- `/help`: the same text in the signed-out frame, open to anyone, with no links into a business.
- A **Help** link sits in the top bar of every signed-in screen (laptop and phone, so also the Android app) and under the card of every signed-out page.

## What it says
- **How filing day works**: nine steps in the screens' own words, from adding sales to marking the return filed and the GSTR-3B worksheet.
- **Common questions**, grouped Filing, Uploads, Invoices, Purchases, Your account.
- **Contact support**: `support_contact` from `landing/site.config.json`, the landing page's value, read at build time (`vite.config.ts` defines `__SUPPORT_CONTACT__`; `web/src/support.ts`). An email becomes a mailto link, an `https://` address a link, other text is shown as it is. While it starts with `TODO` the page says the address is not set yet. Change it in that file only.

- **Get help with a problem** and **Your support requests** (inside a business, not for support viewing under a grant): support requests raised and followed in the app, `docs/SUPPORT_REQUESTS.md` (#812, D-189).

All text is in `web/src/screens/help/helpContent.ts`. Rules for editing it:
- Describe only what the app does today, with its on-screen labels. No tax or legal advice beyond the app's own rules; where a rule is open, say so and point to an accountant.
- An answer about a switched-off feature carries `show`, read from `features` of `GET /me/businesses`. A field the server does not send counts as off.

## Switches (`features` of GET /me/businesses)

| Field | True when refdata is true | Help answers it decides |
|---|---|---|
| `client_workspace` | `workspace.clients.enabled` | All clients view |
| `live_invoices` | both `sales.finalize.enabled` and `sales.finalize.live` (live numbering can be turned on) | "How do I start making real invoices?" instead of "What is a practice invoice?" |
| `payments` | `payments.enabled` | Record payment, Money owed, WhatsApp reminder, UPI QR, bank details |
| `gstr2b` | `purchases.gstr2b.enabled` | Match with GSTR-2B |
| `signature` | `invoice.signature.enabled` | Invoice signature |
| `bill_reader` | `imports.purchase.ai_reader_enabled` | Photo of a purchase bill read by AI |
| `amazon_returns` | both `imports.profile.amazon_mtr_b2c_v1.treatment_confirmed` and `..._b2b_v1...` | Hides "Why can't my Amazon report go into my return?" |

These only hide text. Each module still refuses its own routes while its switch is off. `bill_reader` follows the refdata switch only; whether a reader is configured for the environment is not visible to the identity module.

## Tests
`web/tests/unit/help.test.tsx`, `web/tests/e2e/help.spec.ts` (and both Help pages in `a11y-sweep.spec.ts`), `app/tests/test_help_features_postgres.py`.
