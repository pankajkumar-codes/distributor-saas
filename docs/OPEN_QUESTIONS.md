# Open Questions

Resolve these before the affected functionality is used for live financial transactions. Do not block architecture-neutral groundwork unnecessarily.

## P0 — Must resolve before live invoice and stock workflows
1. For Amazon, Flipkart, and Meesho, who generates the customer invoice today? Does it differ by marketplace, order type, or fulfillment model?
2. What sample CSV/Excel reports are available for orders, invoices, returns/refunds, settlement, and fees? Remove personal/customer data before sharing.
3. At what event should inventory be reserved and physically deducted for each sales channel?
4. What should happen when an imported order arrives after it has shipped or after stock has already changed?
5. Should negative stock be forbidden, allowed with warning, or allowed only to privileged users?
6. What is the required invoice-numbering scope: legal entity, GST registration, document type, financial year, and other applicable rules?
7. Are batches/expiry dates required for the first tenants' products?
8. Which GST scenarios are in scope for the first live tenant? Obtain qualified professional validation.

## P1 — Resolve before finalizing stack/integrations
9. Which accounting systems do Vashi Essentials and target customers use most often?
10. Is Tally installed locally, hosted remotely, or used through another arrangement if it is selected?
11. Is CSV/Excel export sufficient for the first release, or is a specific connector commercially necessary?
12. Expected number of tenants in year one and likely import/report volume?
13. Monthly cloud budget range, including database, storage, backups, monitoring, and support?
14. Preferred hosting region and any data residency or customer-contract requirements? **Answered 2026-11-18: tenant data stays in India (D-094).** Follow-ups below.
15. Who will operate production, handle incidents, and manage backups?

## GSTIN lookup (#249, D-100)

| Question | Provisional | Owner |
|---|---|---|
| Which vendor, at what price, under what contract | Masters India first, GSTZen or GSTVerify as fallback; off until chosen (`docs/GSTIN_LOOKUP.md`) | **Pankaj** (paid service) |
| Does the vendor serve the request from India, and what are its data-processing terms (D-094) | Unconfirmed for every vendor | Pankaj, from the vendor in writing |
| Vendor response shape: address lines, registration date, status words | Unknown until a sample is received; the adapter is written against it | Pankaj sends the sample |
| Lookups per user per hour | 30 (refdata `business.gstin_lookup.per_user_per_hour`, provisional) | PO |

## P2 — Product expansion
16. Should a tenant support multiple legal entities/GST registrations later?
17. Multiple warehouses or stock locations?
18. Customer-specific price lists, schemes, discounts, credit limits, and sales-representative commissions?
19. Subscription plans and usage limits?
20. Direct marketplace APIs, GST e-invoicing, e-way bills, or filing integrations and their priority?

## Own sales invoices, Excel (R1-M5)
- **Not supported in the template yet, each needs a CA answer first:** exports, SEZ supplies, reverse charge, advances received, nil-rated and exempt marking, and an e-commerce operator's GSTIN. The "How to fill" sheet says in plain words that they must not be entered as ordinary rows.
- **Document number shape:** the pattern (16 characters, letters, digits, hyphen, slash) is cited from team/gst/document-fields.md Rule 46(b) and is provisional; a number outside it is held for the seller to check against the invoice, not called invalid. Whether a number reused in another financial year is allowed is the CA's call; today it shows as "changed".
- **Tax checks left to R1-M7:** taxable value times rate against the tax amounts (and the tolerance), intra- against inter-state from the place of supply, and the HSN minimum digits by turnover.
- **Reused document number inside one file (gate before R1-M7):** the reader counts two different documents with one number as lines of one document and does not flag it; the build must check that the rows of a document agree before filing.
- **CGST and SGST differing by a paisa:** answered by the CA go-live queue (D-124): a gap of `imports.cgst_sgst_max_diff` (0.01) or less is read as the invoice states it with a warning; a larger gap is held as `sanity`. Provisional, a judgement; a CA has not confirmed it.
- **Real-month check:** the template ships unverified until the owner fills one real month and runs `scripts/check_reader.py --section own_invoices_excel`.

## Platform readers (R1-M4)
- **CA items still open, not guessed (spec section 5, items 1 to 4):** which date decides the period, how adjustments are treated, shipping basis, cancellation treatment. For Amazon these were answered from the documents on 2026-12-08 (A1 to A8, D-147, #626) and wait on the owner's approval before the switch is turned on.
- **Amazon `Transaction Type` values:** only Shipment, Cancel, Refund and FreeReplacement are read; anything else is held `unknown_txn_type`. Zero-value Cancel and FreeReplacement rows stay out (A1).
- **Amazon promo discounts funded by Amazon (A-4, human CA):** the return follows the invoice's net value; whether an Amazon-funded promo should count at full price (s.2(31)) is the same question as Flipkart cash back (M-3) and Meesho price adjustments (M-5). Shown as a warning, not a gate.
- **Amazon shipping or gift wrap at another rate than the item:** held today; the answer says to report each part at its own rate (D-147). No real file has had one.
- **CA sheet additions (R1-M4):** how Flipkart cash-back credit and debit notes (`cashback_adjustment`) and Meesho quantity-0 price-adjustment rows (`price_adjustment`) enter GSTR-1; how Flipkart Cancellation and Return Cancellation count. Answered 2026-11-28 as judgements (D-124): cash back rows stay held until the seller says "I paid for this cash back" (`imports.cashback_treatment`); a Return Cancellation nets against its Return (`imports.flipkart_return_cancellation`); a Cancellation before shipment is no supply. Still for a human CA: whether a seller-funded bank offer meets s.15(3)(b)(i). Meesho price adjustments keep the old hold until a follow-up applies the same rule. The cash-back statement uses the existing resolve route, so it needs `uploads.create` (owner and admin only; billing and CA cannot); revisit the role when R1b makes the statement change a return.
- **Flipkart column names** not in the spec (tax rate and amount pairs, Cash Back sheet headers, its seller GSTIN column) are guesses until a real workbook is checked.
- **Meesho (R1-M4):** whether a second month shows a stable row id (then the composite key and counter can go); whether `total_taxable_sale_value` includes shipping; the zip entry names (assumed exactly `tcs_sales.xlsx` and `tcs_sales_return.xlsx`); the date formats.
- **HSN length gate before filing (R1-M4 4b review):** the `enter_hsn` fix checks shape only (4, 6 or 8 digits). A 4-digit HSN passes where the seller's turnover may need 6 or 8, and the minimum-digits rule is not built yet. It must be a gate before GSTR-1 build (R1-M7), so a short HSN is not taken as valid for filing.
- **Real-sample check:** reader profiles stay unverified until a real report is run through the local check script (R1-M4 slice 4) by the owner. The EM batches that ask.

## Tax questions for the CA (open; they gate go-live, not the build)
The full text, interim answers and owners are in `team/product/ca-questions.md` in the project files. The interim answer is what the app does until the CA replies. Each one is a dated refdata row, so a different answer is a reviewed refdata change, not a code change.

| ID | Question | Interim answer | Gates |
|---|---|---|---|
| CA-1 | A new invoice, own credit note or marketplace row dated in a return that is filed and locked (or unlocked to fix the ARN): refuse, report it in the next open return, or amend? Also covers numbering scope and cancellation policy | ANSWERED 2026-11-28 (D-124): new invoices dated in a locked or unlocked-for-ARN return stay refused (judgement; a missed invoice can lawfully go in a later GSTR-1 until 30 Nov after the FY, s.37(3), but the app does not offer that at go-live); own credit notes roll forward (settled, s.34(2)); marketplace credit notes roll forward (judgement, `filing.mp_credit_note_locked_treatment`); numbering scope `gstin_kind_fy` matches rule 46(b). Live finalize stays off | S4/S6 go-live |
| CA-2 | When the offline tool's per-row tax differs from the invoice's per-line tax by a paisa, which figure goes in GSTR-1? | ANSWERED 2026-11-28 (D-124, judgement): the invoice's figure; C-17 stays a warning, softer at one paisa or less (`filing.tax_diff_tolerance` = 0.01, nothing blocks) | go-live |
| CA-3 | Is rounding summed HSN quantity half-up to 2 decimals in the export acceptable? | ANSWERED 2026-11-28 (D-124, judgement): 2 decimals, half up, in the export only (`gstr1.hsn_quantity_decimals`); no document states the decimals; stored quantities keep 3 | go-live |
| CA-4 | Marketplace B2B sale: place of supply from Bill To or Ship To? | ANSWERED 2026-11-28 (D-124, settled): Ship To if it is in the same state as Bill To, else the row is held (IGST Act s.10(1)) | R1b go-live |
| CA-5 | Tax-inclusive (MRP-style) prices: may an invoice back-calculate taxable value from a tax-inclusive price, and by which method (`team/gst/tax-computation.md` §6, G14, G15)? | Not offered: R1 computes tax-exclusive only, and G14/G15 are out of the golden tests (EM, 2026-11-03; LLD-4 §15). Since D-107 (Pankaj, 2026-11-26) a line's default rate is MRP / (1 + GST%) rounded to the paisa, still taxed tax-exclusive, so a line can end a paisa or two off its MRP; an exact match needs this method or the round-off line (D-022). Answered 2026-11-28 (D-124, judgement, `invoice.inclusive_price_method`, nothing reads it yet): back-calculate and round half up, with the remaining paisa on the round-off line, which conflicts with D-111 (no round-off) and must be reconciled when built | Pankaj asked for MRP-based rates (D-107); the paise left over show on real invoices |
| CA-6 | Rule 48(1): goods invoice in triplicate; Rule 48(2): services in duplicate. Labels for a services-only or mixed invoice? | ANSWERED by the GST CA expert 2026-11-26 (team/program-lead/ca-invoice-number-copies-answer-v1.md): any goods line means the goods triplicate; services only means duplicate (Original for Recipient, Duplicate for Supplier); no copies are required for e-invoices (rule 48(6)). The app sells goods only, so every PDF keeps the three goods copies (D-113); revisit when services are added | services support |
| CA-7 | Confirm `invoice.number.max_length` = 16 and `invoice.number.charset` (Rule 46(b)) | CLOSED 2026-11-26: confirmed by the GST CA expert; rows are expert_confirmed (#457). Not checked: amendments after about March 2025 | - |

## Facts not verified yet (each has a written fallback)
Listed in `team/docs/build-readiness.md` §2 and §3 in the project files, with owners. The ones that change the design or the budget:
- A Cognito interface endpoint exists in ap-south-1, and the `Admin*` and access-token Cognito calls work through it. Fallback: a NAT gateway (about USD 31/month more per environment), which is a CEO cost decision (D-029).
- Cognito access tokens carry `origin_jti`, and it stays the same after a refresh. Fallback: `event_id`, then a custom claim.
- The RDS master can be granted `app_owner`, and `btree_gist` and `pg_trgm` are allowed. All three were proved on local PostgreSQL 16 (build-readiness 2.1–2.3); the RDS re-check is in S0b. Fallbacks are in LLD-0 §4.1 and §6.2.
- The presigned POST policy and bucket-default KMS (D-036) behave as designed on staging.
- WeasyPrint runs on Lambda within the cold-start and render-time targets (TD-9). Measured locally on x86_64 under the Lambda image (spike, `team/staff2/td9-weasyprint-spike.md`): about 1.3 s cold and 0.3 s warm at 1024 MB. **Still open: the arm64 re-measure on the first staging deploy** (invoke the renderer with `{"task": "selftest"}`; read Init Duration, Duration and Max Memory Used). Fallback: ReportLab.

## Values hard-coded until code reads refdata
The rows now exist in `refdata/` (S0b, LLD-0 §6); each place below still holds the
number and moves to `value_on` in its owner's next PR.
| Value | Where | Refdata row |
|---|---|---|
| 24 h session idle limit | `identity.auth_resolve` (S0a c2) | `auth.idle_hours` |
| 30-day refresh cookie `Max-Age` | `identity/api_auth.py` (the session row's own expiry reads `auth.session_max_days`) | `auth.session_max_days` |

Since S1-c3 the session lifetime, the code TTL and tries, and every sign-up, sign-in, TOTP and refresh rate limit are read through `value_on` (`identity/service/limits.py`).

POST /b already reads `identity.max_owned_businesses` (5, provisional; **Pankaj / PO** to confirm) and the GSTIN and address state codes through `value_on` and `state_name`.

## Auth follow-ups (owner: Senior)
- **Mail timing on sign-up and reset (Staff and Staff 2, #48).** `send_after_commit` sends inside the request. So that both branches take the same time, every branch of sign-up and reset now sends exactly one mail: reset mails an unknown email a `reset_no_account` notice, as sign-up mails `already_registered` (EM decision, #48). Long term, when SES lands, send auth mail off the request path (outbox or worker), so a slow send can't show in the reply at all.
- **`reset_no_account` wording (provisional; PO or Designer to confirm).** "Someone asked to reset the password for this address, but there's no account with it. If that was you, you can sign up here; otherwise, ignore this email." It carries no code and no link other than sign-up.
- **Change password after the provider accepted it (done in S1-c4c1).** If tx B fails after `ChangePassword` succeeded, the request logs at ERROR, still calls the provider's global sign-out so the old tokens die, and returns 500. The session rows stay until their idle limit.
- **Two nits (decided in S1-c4c1).** `/me/password` refuses a new password equal to the current one (422 `password_unchanged`). `PATCH /me` writes **no** audit row for a name change: the name is display text, it grants nothing, and LLD-1 §12 lists no action for it. Revisit if the PO wants it in the activity view.
- **TOTP enrolment (S1-c4b).** `/me/totp/confirm` has no app-level rate limit: it needs a live session, and Cognito limits `VerifySoftwareToken` itself (to verify in S0b). `users.totp_enabled_at` only mirrors the provider for `GET /me`; if the provider call succeeds and the transaction then fails, the flag is stale until the next change. Sign-in always asks the provider.
- **Provider error mapping (done: S1-c4c1 for the fake, S1-c4c2 for `identity/cognito.py`).** `AuthRefused` codes: `not_authorized` (wrong current password) is 422 `current_password_wrong`; `token_invalid` (an access token the provider no longer accepts) is 401; `password_rejected` is 422 `password_weak`; `rate_limited` is 429 with `Retry-After: 60` (provisional); anything else is a 500, never a guess. The adapter maps `NotAuthorizedException` by its message (wrong password or token expired or revoked), `InvalidPasswordException`, and `LimitExceededException` / `TooManyRequestsException`.
- **CognitoAuthProvider is tested only against botocore's Stubber (S1-c4c2).** The Stubber checks each call's parameters against Cognito's API model, but no real pool has been called. Before go-live, S0b's LLD-1 §7.4 checks must pass on staging: C1 (`origin_jti`), C2 and C7 (the admin and access-token calls through the interface endpoint), C4 (`AdminDeleteSoftwareToken`, which is in the API model), C5 and C6. The NotAuthorizedException message text that tells an expired token from a wrong password ("Access Token ...") is also to be confirmed there. Also confirm there that the JWKS fetch (`{issuer}/.well-known/jwks.json`) works from the API Lambda over the cognito-idp PrivateLink endpoint (Staff 2, #77). For C4, call `remove_totp` twice on the same user and confirm the second call succeeds; if Cognito refuses it (TOTP already off, no software token), map that error code to success in the adapter, because S2-b's recovery retries call it again (EM, #77).
- **`limits.read` opens one short read-only transaction per request (Staff 2, #48 nit; deferred).** Fine with the refdata reader's snapshot cache. If background refresh polls show up in RDS connection counts, serve the limits from the cached snapshot without a transaction.
- **`/me/password` is not on `me_uow` (S1-c4).** `rate.hit` must commit before the first transaction, so the route resolves the caller in its own short transaction, the same check `me_uow` runs (`service/account.py`).
- **`PATCH /me {name}` has no product rule yet.** The code trims it, stores a blank as no name, and refuses more than 100 characters or any character that is not printable, such as a line break or a direction override (422). **PO** to confirm the limit and whether a name is required.

## Support (S2) follow-ups (owner: Staff)

- **TOTP recovery at the provider (S2-b, fake only).** Confirm runs `remove_totp(sub)` before the database step, so a retry after a database failure calls it a second time. The Cognito adapter (S1-c4c2) must make `AdminSetUserMFAPreference` off plus `AdminDeleteSoftwareToken` harmless when TOTP is already off. `AdminDeleteSoftwareToken` is still an unverified name (LLD-1 C4).
- **Recovery limits (provisional refdata, RM42-4).** `support.totp_recovery_per_support_user_per_hour` = 10 and `support.totp_recovery_per_email_per_day` = 3. PO to confirm.
- **Support grants (S2-c, S2-d).** The owner's `POST`, `POST …/revoke` and `GET /b/{id}/support-grants` (LLD-2 §6.1) and support's own `GET /support/grants` (§6.2) are built. The length is refdata `support.grant_hours` = 24 (provisional, PO), read on the database's date in India, the same clock as the grant's start and expiry. A grant that a newer one replaced shows as `revoked` with the owner who gave the new one as `ended_by`; LLD-2 names only `expired | revoked`, so there is no separate "replaced" state: the replaced grant gets its own `support.revoke` audit row with reason `replaced`, and the new grant's `support.grant` row names it in `data.replaced`. Revoking a grant that already ended is 409 `grant_ended`. `GET /support/grants` lists live grants on businesses that aren't closed (a closing business stays open to support, as `auth_resolve` allows) through the definer `identity.auth_support_grants()`, with the business's account name (`identity.businesses.name`), not the legal or trade name from the business profile; PO to confirm which name the support banner shows. The list is team-wide (every support user with TOTP on sees every live grant) and listing writes no audit row, by design: it shows only what the owner chose to share, and every page support opens is a `support.view` row (LLD-2 §6.2, Staff 2 on #92). Web (S2-e): Settings › Support access gives and ends access for owners and shows it read-only to admins. The button names no hours, because the length is refdata; the card shows the end time the server sent. The mock's "How long" choice and "See what support viewed" link are left out until a second length exists and the audit-log screen is built. Designer and PO to confirm. Web (S2-f): support staff land on `/support` (sign-in and `GET /me/businesses` carry `is_support`), a list of the businesses they may open with when access ends; every screen of such a business shows a fixed "Support view · read-only · ends <time>" banner. Both lists refresh when a grant ends. The owner's hint now says support "can see your data but can't change anything or file returns" (EM on #95: opening a PDF is a view).
- **Two-step sign-in screens (S1/S2 web, TD-4a).**
  - **Settings › Two-step sign-in** is at `/b/{id}/settings/security` (LLD-1 §11.2) for every member, linked from Home. It is off by default. Turning it on shows a QR code drawn in the page from the server's secret with `qrcode`, plus the key in groups of four, then takes one code. The secret is never stored and is dropped once TOTP is on. Turning it off asks "Turn it off?" first. On 409 `reauth_required` the page signs the user out and sends them to `/signin?next=` this page.
  - **Who is prompted.** Owners and CAs get a "Protect your account" card on Home while it's off (H-1 item 3); no other role is asked.
  - **Support staff.** They have no business, so their page is a new route, `/account/security`, not in LLD-1 §11.2. A support user without TOTP gets 404 from `/support/grants`; `/support` then checks `GET /me` and sends them to turn it on (L2-5) instead of showing not found.
  - **Support's removal screen.** `/support/totp-recovery` takes the account email, mails the code, then takes the code the person reads out (LLD-2 §6.3). Its words are the same whether or not the account exists, as the server's reply is. LLD-2 §6.3 puts it under `is_support` plus TOTP, not under a business grant, and it's built that way.
  - **Sign-in.** The sign-in code step shows the PO's "Lost your phone? Contact support." (RM2-29). There is no support contact address to link yet; **PO** to supply one.
  - **The authenticator label** is `APP_NAME = "Kartaa"` (`web/src/brand.ts`), the product name decided by the CEO on 2026-11-18. Accounts enrolled before that keep the old label "Business Hub" in their app.
  - **Designer** to confirm the wording and the QR layout.
- **Support users and memberships (AC2-14, done in S2-b).** Triggers refuse an active membership for a support user and refuse making a member into support, so a support user always reaches a business through a grant (TOTP required, read-only, every view audited), never as a member. Existing data: none in any environment yet.

- **Audit log CSV export (S2-h).**
  - **Where the file goes.** `POST /b/{id}/audit-log/exports` logs `audit.export` and queues `audit.export_csv`. The job writes `audit-exports/b/<b>/<job>/audit-log.csv`, and the status route hands out a 60-second link.
  - **Deviation from LLD-2 §7.** LLD-2 §7 names `documents.rendered_files` (kind `audit_csv`), but that table doesn't exist yet. Until it does, the job ID is the file's handle, as for draft previews (D-042).
  - **How long files are kept (closed, EM 2026-11-09, #108).** The files expire after 1 day, and their old versions 1 day later, under their own lifecycle rule. They are in a separate `audit-exports` area so the rule doesn't touch `exports/`, where LLD-6 data exports (30 days) and LLD-5 return files (re-downloadable) will live. A user who needs the file again exports again. The Terraform is written, not applied.
  - **Row cap.** The cap is refdata `audit.export_max_rows` = 50,000 (provisional, LLD-2 §7). Above it, the job fails with `narrow_filter` and writes nothing. PO to confirm the number.
  - **Screen (S2-i).** Settings › Audit log is at `/b/{id}/settings/audit`, for owners and admins, linked from Home. It has the period, person and kind filters, Load more, and Export CSV, which polls until the file is ready. The export status reports `expired` once the file is a day old or gone, and the screen then asks the user to export again. Rows link only to screens that exist (business details, filing, support access, a product, a customer); invoices, returns, drafts and the Team tab show as text until they are built. The mocks' "See what support viewed" link from Support access is still to do. Designer to confirm the filter layout.
  - **File format.** UTF-8 with a BOM, so Excel shows Indian names correctly. Times are in IST (`When (IST)`). "Reason or detail" is the reason followed by the allowlisted details as `key: value`.

- **Own sales invoices as a platform (S-1, ON-2, BRD v1.2).** `PUT /b/{id}/channels` and `GET` carry a fourth boolean, `own_invoices`, required on the PUT (a client that sends only the three marketplaces gets 422, never "off"). It is one more row in `business.marketplace_channels`, whose name is unchanged. The server accepts an empty choice: ON-2 says one or more can be chosen, and the web enforces that on the onboarding step. Nothing else reads the channels yet; upload sections for chosen platforms (GF-13) come with R1b.

## Business profile (S1-d) items waiting on the GST expert or PO
| Item | What the code does until then | Source needed |
|---|---|---|
| Enrolment number pattern (LLD-1 §15) | Accepts any non-blank value, stored trimmed | A cited pattern for the Notification 34/2023 enrolment number |
| What an enrolment-number business may do in R1 | Stored; `ready_for_documents` will report `gstin` missing (S1-d2) | PO and GST expert |
| Rule 61A window rows `qrmp.option_window.open_offset_months` (-2) and `close_offset_months` (1) | Loaded as provisional tax rows from the GST expert (`team/gst/refdata-lld4.md` §5, CGST rule 61A(1)); `outside_window` is now raised. If the rows are missing the window is unknown (`window_unknown`), never guessed | GST expert re-reads the CBIC page (their open item 6) and confirms; `einvoice.aato_threshold` is in that file's §2 |
| How far ahead a frequency may start, `business.frequency_max_quarters_ahead` (4) | A provisional product row; later starts get 422 `effective_from_too_far` | PO confirms |
| When `portal_stricter_reading` applies (LLD-1 §8.4) | Never raised: LLD-1 names the warning but not its condition | GST expert or CA states the condition |
| L1-13 first frequency row back to the FY start | Allowed for a business's first row only; later rows need the current quarter or later | PO and GST expert confirm |
| Address state different from GSTIN state | A warning, `address_state_mismatch` (L1-12, BRD ON-3); `gstin.md` §4 says refuse | GST expert confirms |
| 14th GSTIN character not `Z` on the business's own GSTIN | A warning, `gstin_not_z` (`gstin.md` §1, §4 item 5) | none |
| Home checklist link for the team screen (`/settings/team`; company, filing, marketplaces, products and customers are built) | Home returns these paths under `/b/{id}`. The web links only to a screen it has (`web/src/screens/home/links.ts`, LLD-6 RM46-J7) and shows an "Upcoming" tag for the rest. Team and invitations are R4, so only that item is tagged | Designer confirms the "Upcoming" state |
| Home checklist count when the server sends a key the web has no label for | The rows leave that item out, but "N of M done" is the server's count, so it can disagree with the rows shown until the web adds the label | Designer and PO: count only shown rows, or keep the server's count |
| Products list: a taxable product with no rate on today's date (only a future-dated rate) | Its GST rate column shows "—" with no chip; the invoice screen will refuse it on that date (`no_rate_on_date`, LLD-3 §3) | Designer: is a "No rate today" chip wanted on M8 |
| Product form: the same field changed by the user and by someone else (after the "someone changed this product" banner) | The user's value wins: it stays in the field with "Now saved as: X" beside it, and is sent on the next save. A field only the other person changed takes their value, with "Someone else changed this." | Designer confirms |
| Rate history copy (M8): "This product's GST rate changed recently. Check invoices dated around the change.", "Confirmed with CA (your note)" shown as "Yes (note)", and "Until" as the day before the next rate starts | Provisional, in `web/src/screens/products/RateHistory.tsx`; the recency window is the server's refdata `catalog.rate_change_warning_days`, so the web names no number of days | Designer and PO |
| M9 Customers has no artboard in mocks v11 (`team/design/mock-coverage.md`, BH-3) | The web follows M8: list with Active/Archived/All tabs, "Search by name or GSTIN" (the server matches a name fragment or a GSTIN prefix), columns Customer, GSTIN ("Unregistered" when none), Billing state, Credit days; chips are the server's warning messages | Designer draws M9 (list, form, GSTIN error, missing state, empty state) |
| Home checklist labels | Provisional, from M3, in `web/src/screens/home/HomePage.tsx`: Business details, Filing frequency, Marketplaces you sell on, Add your first product, Add your first customer, Invite your CA or a teammate | Designer and PO confirm (with the six items, LLD-1 §10) |
| Onboarding labels that would name an amount: the turnover band and the e-invoicing history question (mock v11 and `refdata-lld4.md` say "₹5 crore") | The web names no amount: "Up to the limit for quarterly filing (QRMP)" / "Above that limit", and "…been above the e-invoicing limit in any financial year since 2017-18?". No threshold is in refdata yet | GST expert loads the thresholds with citations; PO and Designer confirm the words, or a refdata route serves the label |
| What the turnover band is measured against: `business.turnover_band_threshold` (₹5 crore, rule 61A QRMP limit) | A provisional tax row (the figure not re-read on the CBIC page). `business.hsn_min_digits` and `einvoice_status` use a band only when it settles their rule: "up to" a band limit at or below the rule's threshold, or "above" one at or above it; otherwise the stricter answer (6 digits; `unsure` for e-invoicing when a band is above a lower limit). Today all three thresholds are ₹5 crore. The invoice's "tell us last year's band" block (`business.hsn_band_missing`) uses the same condition, so it is shown only when an "up to" band could lower the count | GST expert confirms the row and its citation (LLD-1 [S4P-1]); listed as a validation item in `team/product/ca-questions.md` |
| HSN minimum digits by turnover: which FY's band (LLD-1 §8.3 says "the FY of `on`") | Uses the band of the FY **before** `on`'s FY, as the cited rule says (AATO in the preceding FY, `refdata-rates-uqc.md` §5(b)); no band gives 6 digits. No rows before 01-04-2021, so an earlier date raises `RefdataMissing` | LLD-1 erratum [S4P-1] (done, Lead); GST expert for the pre-2021 rule if ever needed |
| HSN on B2C invoices at AATO up to ₹5 crore | Notification 78/2020-CT (as cited in `refdata-rates-uqc.md` §5(b)) makes the 4-digit HSN mandatory on B2B invoices and optional on B2C ones at that turnover, but LLD-4 §3.4 blocks a missing or short HSN on every invoice, B2C included. The code follows LLD-4 (the stricter rule) | PO product choice: keep blocking on B2C, or relax to a warning for B2C below the band (raised by Staff on #85) |
| Onboarding warning words (`window_unknown`, `outside_window`, `last_return_unfiled`, `aato_above_threshold`, `address_state_mismatch`, `pan_shape`, `gstin_not_z`) | Provisional text in `web/src/screens/onboarding/warnings.ts`; each says "check with your CA" and names no date or amount | PO and GST expert confirm |
| Frequency `effective_from` from onboarding | The current quarter's start, in India's time zone; the web never offers the FY start that L1-13 allows a first row | PO confirms, with L1-13 |

## Catalog (S3) items waiting on the GST expert, CA or PO
| Item | What the code does until then | Source needed |
|---|---|---|
| **HSN 8-digit cap** (`hsn.pattern`) | Accepts 4, 6 or 8 digits from the provisional refdata row; the lower bound 4 is cited, the cap and the even lengths are not | GST expert, `team/gst/refdata-rates-uqc.md` open item 6: primary texts of Notification 78/2020-CT and 12/2017-CT and the e-invoice schema's HSN length |
| `gst.rate_values` sets, especially 6% after 22-09-2025 and the end of 28% on 01-02-2026 | Refuses any rate not on the provisional list for its date | CA via the GST expert (open items 1 and 2) |
| HSN minimum digits by turnover (`hsn_min_digits`) | No warning in catalog yet; LLD-4 blocks at finalize once built | business refdata, `refdata-rates-uqc.md` §5(b) |
| Product limits (`catalog.product_code.max_length` 40, `catalog.rate_valid_from_max_days_ahead` 366) | LLD-3's proposals, provisional | PO |
| Customer limits (`customer.credit_days_max` 365, `address.pin_pattern` six digits not starting with 0) | LLD-3's proposals, provisional | PO |
| Product import limits (`catalog.import.max_bytes` 2 MB, `catalog.import.max_rows` 5,000, `catalog.import.keep_days` 90) | LLD-3's proposals, provisional | PO |
| Rate-change warning window (`catalog.rate_change_warning_days` 30, inclusive) | Warns when the rate in force began at most 30 days before the date | CA (tax-computation §5 [CA]) |
| **A live rate that has left `gst.rate_values` by the invoice date** (for example a rate entered while it was on the list, read for a date after the list dropped it) | Catalog checks a rate against the list for its own `valid_from` only; `product_for_line` returns it with no flag (#52 review) | **LLD-4** decides: a `rate_not_on_list_on_date` flag from catalog read against refdata for the line's date (never a hard-coded date), and whether finalize warns or blocks; the CA says which |

## Finalize (S5, D-044)
- **Turning finalize on (CA, then CEO or Pankaj):** refdata `sales.finalize.enabled` ships `"false"`, so finalize is a 404 and issues no numbers. Flip it with a new row only after the CA confirms the invoice-numbering scope (D-010, CA-1). The scope the code uses today is `sales.numbering_scope` = `gstin_kind_fy` (LLD-4 L4-2), provisional; another scope would need code and a migration for its unique index. **Answered 2026-12-14 (D-154, #690):** Pankaj approved production; both switches are `"true"` from 2026-12-14 by dated refdata rows.
- **F1 is practice only.** No `series_settings` row, or `practice_mode` true, gives a practice document (`PR-0001`, refdata `sales.practice_prefix` and `sales.practice_width`, both provisional product rows). A business set to live numbering gets 422 `live_numbering_unavailable` until F2 (return assignment through the Senior's filing interface, `lock_gstin`, the e-invoicing block). The settings screen writes prefixes (#461), and the owner turns live numbering on there (#477, D-121).
- **Not yet in F1:** the PDF render job after finalize, the `invoice.first` usage event, and branding in the snapshot (empty until LLD-1's branding table lands). A document's `print` holds the seller and buyer as they were at finalize.

## Invoice drafts (S4) items waiting on the GST expert, CA or PO

- **Place of supply 96 (other country) on a draft (S4-b3).** `pos_override = "96"` is refused (`pos_other_country_unsupported`) because exports and SEZ supplies (zero-rated, LUT or IGST paid, their own GSTR-1 tables) aren't modelled. GST expert and PO to say whether R1 needs them.
- **A draft's own ship-to stays as typed (S4-b3).** Without `ship_to` a draft copies the customer's delivery address on every save; with one it keeps what was sent, even if the customer's address changes later. A web form that sends back the copied address therefore pins it. Designer to decide whether the form sends `ship_to` only when the user enters a different address (recommended).
- **Case B consignee.** The ship-to's `name` is the consignee printed as the delivery party; a consignee GSTIN is not taken. GST expert to confirm none is needed on the invoice (document-fields.md).
- **Draft list totals (S5-a).** `GET /drafts` shows each draft's `total` and `ready` (no blocks) as of its last save, kept on the draft (`total`, `block_count`, `computed_at`, `computed_method`) rather than recomputed per row. They can go stale when a product's rate or refdata changes after the save; finalize always recomputes (LLD-4 §4), and the draft screen recomputes on every save. Drafts saved before S5-a list with nulls and count as not ready until saved again. The list pages by an opaque cursor over (updated_at, id), not an offset. Designer to confirm the list wording ("as of last save" is not shown today).
- **Who may see drafts (closed, EM 2026-11-09).** Every draft route needs `documents.create` (LLD-4 §9): list, read, PDF preview (ask and poll) and the preview job's own re-check, so a CA sees invoices only once finalized and gets the role-denial 404 on drafts. Finalized-invoice PDFs stay on `documents.view`.

## GSTR-1 sections (S6 groundwork) items waiting on the EM, GST expert, CA or QA
| Item | What the code does until then | Source needed |
|---|---|---|
| Invoice and note value on supply lines (LLD-5 §5 needed it; view contract v1 lacked it) | **Resolved 2026-11-09 (EM, D-043):** view contract v1 gains `doc_value` (LLD-5 erratum [S6-1]); `SupplyLine.doc_value`, filled by `sales.compute.filing_lines` | — |
| L5-7 reconciliation for a QRMP quarter with locked IFFs (its Table 12 covers the IFF months; its liability tables don't) | **Resolved 2026-11-09 (EM, D-043):** the quarter reconciles with its IFF builds added (LLD-5 erratum [S6-2]); `reconciliation_gap(build, iff_builds=...)` | — |
| Credit notes netted in Table 12 (gstr1-examples A6 [CA]); quarterly Table 12 covering IFF months (Part B [CA]) | **Resolved 2026-11-28 (D-124):** netting is settled by GSTR-1 FAQ Table-12 Q4 (CDNR in the B2B tab, CDNUR and B2CS netting in the B2C tab); the quarter keeps the wider member set as built. Neither is listed in `pending` any more | — |
| Row tax (CA-2) and Table 12 quantity (CA-3), including value-only credit notes | Row tax = sum of the invoice lines' stored tax; quantity keeps 3 decimals (the export rounds to `gstr1.hsn_quantity_decimals` = 2); a credit note subtracts its own quantity, so a value-only note (quantity 0) reduces value only. Answered 2026-11-28 as judgements (D-124), provisional, so both stay in `pending` | A CA's confirmation (judgement only) |
| A B2CS row that nets negative (E3) | Kept in the build; LLD-5 check C-12 blocks export until QA confirms the template accepts it | QA open item 3 |
| b2cs Type (E/OE) and e-commerce GSTIN | Not on the section rows; own sales are Type OE (`gstr1.b2cs_type_own`, settled 2026-11-28), filled by the export mapping (LLD-5 §7). Marketplace sales are Type E with the operator's GSTIN (`gstr1.b2cs_type_marketplace`, provisional, R1b); the JSON key `etin` is unverified until the first real portal upload; the Table 14 TCS tab is not exported | First real portal upload; R1b |
| Table 12 Description column | Not on the section rows (supply lines have no product name); the export mapping decides | GST expert, with the template mapping (LLD-5 §7) |

## Refdata rows to confirm (S0b)
Every row in `refdata/` is `provisional`. Before go-live:
- **PO:** the `auth.*` and `identity.max_owned_businesses` rows (`kind: product`). The
  BRD gives the ON-1 numbers; the sign-in, refresh, step-up and business-limit numbers
  are LLD-1's.
- **CEO or Pankaj (PO call):** `sales.draft_keep_days` = **180** (LLD-4's proposal).
  Drafts left unsaved this many days are deleted once `retention.purge_drafts` is switched
  on (it ships off). Confirm the number, or give another. Note that a deleted draft leaves
  no per-business trace (the run row has counts only, no business or draft ID, and no audit
  row), and nothing warns the user before a draft goes.
- **GST expert or CA:** `invoice.number.max_length` (CGST Rule 46(b) via GSTZen; the
  rule's own start date); `invoice.number.charset`, which allows lower-case letters
  because the rule says "alphabets" while team/gst/document-fields.md row 3 writes A-Z
  (the expert to confirm which, and whether uniqueness is case-insensitive); `gstr1.offline_tool.max_lines` (10,000 used, the tool's help says
  about 19,000), `filing.locked_return_treatment` (interim `refuse`, CA-1), and the
  state codes. Every code is dated from 2017-07-01; **26** (merged UT, 2020) and **38**
  (Ladakh) began later and their start dates are not verified; 25 and 28 are not loaded.
- The sandbox could not reach gstzen.in or docs.cleartax.in, so those rows'
  `last_checked` is the date the GST expert read them (2026-10-14), not a fresh check.
- Confirming a row means changing its `status` and adding `confirmed_by` (who, and the
  question or message it answers) and `confirmed_on` in the same PR (D-038).

## Job runner follow-ups (S0b, D-039)
- `retention.purge_operational()` is built (D-041) and ships **disabled**. Still open:
  - **Periods (PO):** every row in `refdata/values/retention.yaml` is a provisional LLD design period, not a statutory one: jobs and sent outbox 14 days, idempotency keys 24 h, pending sign-ups and codes 24 h, sessions and closed invitations 30 days.
  - **Rate windows:** settled by #474: `retention.rate_window_keep_hours` = 48 (provisional), twice the longest window in use (one day, support TOTP recovery per email). PO to confirm.
  - **Switching it on:** a refdata change after a dry run on staging, which waits for the staging decision. The retention Lambda and its two schedules exist in Terraform, both schedules disabled.
  - **Sessions past the 24 h idle limit** but before absolute expiry are kept until absolute expiry + 30 days. That is conservative; LLD-1 §12 names only revocation and absolute expiry.
- `retention.purge_drafts()` is built (LLD-6 §6.2) and also ships **disabled** (`retention.purge_drafts.enabled`); the daily `retention` run calls it after `purge_operational`. Still open:
  - **Period (PO):** `sales.draft_keep_days` = 180 is LLD-4's proposal, provisional.
  - **Which clock (PO):** "open longer than N days" is built as N days since the draft's **last save** (`updated_at`), so a draft still being worked on is never deleted; counting from creation would delete drafts edited last week. Opening or previewing a draft is not a save and does not reset the clock. Drafts are not GST records, so there is no statutory floor.
  - **Telling the user:** nothing warns before a draft goes. A "drafts older than N days are deleted" note on the drafts list is the designer's call.
- `retention.purge_uploads()` is built (R1-M3, TD-18) and ships **disabled** (`retention.purge_uploads.enabled`); the daily run calls it after `purge_drafts`. It expires stale pending uploads (`imports.upload.pending_minutes`, 60) and marks raw files gone after `imports.upload.keep_days` (730 since D-158; 90 before); the object is deleted by the bucket lifecycle (Terraform `upload_retention_days`, 730). Still open:
  - **Period (Pankaj, 2026-12-14, D-158):** files go only after the annual GST return. 730 days from upload is the interim rule; the GSTR-9 build replaces it with a rule tied to the annual return. Change the refdata row and the Terraform variable together. The annual-return rule is built (D-162, `docs/ANNUAL_RETURN.md` section 8); 730 days stays as the backstop for a year with no recorded annual return.
  - **Records vs raw files:** import rows and decisions are kept after the raw file goes (they are not statutory GST records; whether they need their own limit is for the CA sheet).
- A job whose last SQS message is lost while `failed_retryable` stays there; the outbox sweep only resends unsent rows. The DLQ alarm covers exhausted messages, not this. A "stuck jobs" sweep can come with the alarms (TD-24).
- The real-S3 policy checks (limit + 1 byte, other key, after 5 minutes, other KMS key) are QA's staging checks (HLD §6.5); the local store only mirrors them.

## PDF renderer follow-ups (D-042)
- **arm64 re-measure** on the first staging deploy (above). CI only builds and checks the arm64 zip; it renders on x86_64.
- **S4 render pipeline: done for the draft preview** (D-042). It has the worker's put and send, and the renderer's read, write and KMS grants (no delete: inputs expire), a deny-all `url_fetcher`, escaped fields, and the planted-URL and no-partial-PDF tests. Still open:
  - ~~**Tax on the preview.**~~ Done: the preview prints the computation's figures and its blocks (D-042).
  - **Finalized invoices.** A template titled "Tax Invoice", with the number and the snapshot, comes with finalize, behind the **[CA] template approval** (T-305 gate, `team/gst/document-fields.md`).
  - **Bengali script: done.** Noto Sans Bengali Regular and Bold (static, OFL, hash-pinned at the same notofonts commit) are bundled. The arm64 zip went to 28.1 MB zipped and 89.7 MB unzipped, under the 32 MiB and 110 MiB gates. The self-test checks that Bengali text uses it.
  - **Line cap.** 1000 lines took 12 s locally. Drafts are capped at 200 lines (`drafts.MAX_LINES`), within the 60 s timeout.
  - **A failed render: done.** On the try that sends the message to the DLQ (the queue's `maxReceiveCount`, 5), the renderer writes `failed.json` (an error code only) where the PDF would be. The status route then reports `failed` / `render_failed`, and a PDF from a later DLQ redrive still wins. A last try killed by the Lambda timeout or out of memory writes nothing, so the status route also reports `render_failed` for a job with no PDF `render.GIVE_UP_AFTER` (5 × 360 s, 30 minutes) after it queued the render. Two limits (Staff, #102): the 30 minutes doesn't count time a message waits in the SQS backlog before its first try, so a long render backlog can show `render_failed` before the renderer got to it (a PDF that lands later still wins); and the deadline is anchored on the job's `updated_at` (when it finished, right after queuing the render) rather than a stored request time. Follow-up: record the request time with the render and anchor on it.
  - **Styling** is the Junior's (`renderer/renderer/template.py`).
- **Renderer input (decided and built, D-042):** `render-input` is a storage area with a 1-day expiry, written by the worker and read once by the renderer. The logo travels inside the input and the fetcher hands it out under one fixed name, like the signature (decided with the logo feature, D-142, #613).
- **Idle SQS polling.** Lambda polls a trigger queue even when it is empty, so the render queue adds SQS requests every month. With the jobs and mail queues it may pass SQS's 1 million free requests (about USD 0.40 per further million). Check on the first staging bill.
- **Devanagari proof:** the self-test shows the glyphs are shaped and that only Noto fonts are embedded; an Indian-language reader should check a real invoice before launch.
- **Other scripts** (for example Bengali for West Bengal sellers) each add one Noto family, about 0.2–0.5 MB per weight. That is a product decision.

## Test launch deployment (D-131, 2026-11-29)
Only Pankaj can do these; each has a recommendation. Steps: `docs/RUNBOOK.md`, "First deploy".
1. **Final product name and domain: done.** Kartaa, `kartaa.co.in`, bought at Spaceship (2026-12-08); hosting AWS only (D-148).
2. **Name servers:** after step 3's bootstrap, set the four Route 53 name servers at Spaceship.
3. **AWS:** run `infra/bootstrap` once; request the Lambda quota of 156 (deploy with `RESERVE_CONCURRENCY=false` meanwhile); move to a paid plan before 2027-01-25 (P-5). Certificates are now made by Terraform.
4. **GitHub:** the `prod` environment with required reviewers, main only, and its three variables (no secrets).
5. **Approve the first production deploy** (paid resources, about USD 49 a month).
6. **SES production access** for the domain, so invites reach any address.
7. **Support contact: decided** `support@kartaa.co.in` (Pankaj, 2026-12-08, #634); it still needs a mailbox (for example Zoho Mail's free plan) and its MX records (`docs/RUNBOOK.md`, First deploy step 10). The other landing placeholders (`landing/site.config.json`). The app's Help page (D-141) shows the same `support_contact`.
8. **Privacy policy and terms**, written or checked by a lawyer, before businesses upload GST data; and the breach-reporting obligations (CERT-In directions, DPDP Act) confirmed.
9. **A human CA check** of the filing rules and the **portal test upload** of a Kartaa GSTR-1 file, before customers file from Kartaa's files (not needed to deploy).
10. **Own GST registration:** the earlier rule was "before production"; decide whether it still comes before a free test launch.

## Staging infrastructure follow-ups (S0b, D-040)
- The `purge` (hourly) and `retention` (daily, 02:30 IST) schedules target the `retention` Lambda (L6-5) and stay **disabled** until the staging decision; each rule is also off in refdata. Raw uploads now expire 90 days after upload through the `uploads/` lifecycle rule (TD-18; `upload_retention_days`).
- **Mail wording** (`platform_common/mail_templates.py`) is a first draft with no product name and no code lifetime in it. The PO should review it before launch.
- **Backlog (infra):** a least-privilege policy for the deploy role. Today it needs broad rights to create the stack (docs/DEPLOYMENT.md).
- **Staging checks only a real AWS account can answer** (QA and Staff 2, at the first staging deploy): whether CloudFront passes `Authorization` and cookies through to the JWT authorizer with the managed AllViewerExceptHostHeader policy; whether the Cognito endpoint exists in ap-south-1 and the admin calls work through it (tech plan §4.5); the exact Cognito admin actions CognitoAuthProvider uses (S1-c4), so the IAM list can be trimmed; `SHOW max_connections`; and the account's Lambda concurrency quota.
- **Pankaj:** the staging decision (no AWS resource exists or is created until he decides), the domain (CloudFront aliases, the ACM certificate, and the SES identity, `mail_domain`), and creating the OIDC deploy role and repository variables listed in `.github/workflows/deploy-staging.yml`.
- **Prod endpoints sit in one AZ**, like staging's. If that AZ fails, the Lambdas lose SQS, Parameter Store and Cognito until it recovers. A second AZ doubles the endpoint line (about USD 28.5 a month more). Decide with Multi-AZ RDS at public launch (TD-22).
- The HTTP API's own `execute-api` URL also answers. It applies the same authorizer and app checks, but it bypasses CloudFront's response headers. Restricting it to CloudFront needs a shared-secret header or a WAF, and is not done.

- **Cross-check rounding (R1-M6).** The Excel-versus-PDF cross-check (slice 3) compares money by exact Decimal equality with no tolerance. Whether a difference of a paisa from rounding is acceptable, and CGST and SGST differing by a paisa, is a question for the CA (same as the M5 plan's).
- **PDF layouts the free reader cannot read yet (R1-M6).** Tax split over two heading rows, labels above their values, scans and photos. Real accuracy is unknown until the owner runs his own PDFs through the local checker.
## R1-M7 (GSTR-1 build from uploaded rows)
- **Period date for Flipkart and Meesho rows** (CA question sheet M-4): answered by the GST CA expert and approved by the CEO (D-127, issue #543). Flipkart sales `buyer_invoice_date` and cash back `invoice_date` are `expert_confirmed`; Meesho sales `manifest_date,order_date` and returns `cancel_return_date` are `provisional`. Two Meesho warnings (a date whose month differs from the file's `month_number`; a return dated on the last day of a month) never block. Not compared: the file's `financial_year`, whose written form is not confirmed. A human CA has not seen the Meesho rows. The Amazon row (credit note date, else invoice date) is still provisional and needs the CA's check.
- **A number reused in another financial year:** treated as another document (identity includes the FY of the document date); rests on the "unique per financial year" reading in document-fields.md, Rule 46(b). Needs CA check; no user text states it as law.
- **Check tolerances:** none chosen. Taxable value x rate against tax, intra/inter-state from the place of supply and the seller's state, and CGST against SGST are report-only findings with the difference shown; the CA decides any tolerance (including a paisa after rounding) and whether any becomes a block.
- **Debit notes** are in GSTR-1 since D-118 (#462): Table 9B note type D, or netted into B2CS. Only uploads confirmed before D-118 are still "not in this return yet", and export still refuses while any is unsummed.
- **Operator GSTIN, Table 14 and TCS** are not in R1-M7; marketplace rows build under the own-sales (OE) assumption and the screen says so.
- **R1-M7 slice 2: which platforms may be confirmed.** Amazon, Flipkart and Meesho stay refused (`treatment_unconfirmed`) until the CA items listed per profile in `team/engineering/r1-m7-gstr1-build.md` section 10 are answered. M-1, M-2, M-9 and V-2 are common to all; M-4 blocks Flipkart and Meesho.
- **R1-M7 slice 2: retention of confirmed documents.** Documents, lines and period confirmations are insert-only for every role, so a closed business's confirmed documents can be neither edited nor deleted. How they are retained or removed under the tax-record rules is a CA and legal question; nobody should disable the trigger to answer it.
- **Condition on the future PDF `treatment_confirmed` flag (R1-M6/M7).** Confirming the same invoice from an Excel run and from a PDF run would find the existing document and attach a second, identical set of lines. Before that flag is set, confirm must skip or refuse a line whose `line_key` already has a live line on the document (unless the row is `changed`); the slice 3 cross-check owns this. Confirms are now serialised per business so a concurrent pair cannot reach the unique index. The screen for a refused PDF confirm must say the PDF is not confirmed yet, not that it waits for the CA.
- **Debit notes in GSTR-1 (R1-M7 slice 3). SETTLED by D-118** on the GST CA expert answer v2 §3 and GSTR-1 FAQ 17 and 19: the same classes as a credit note, note type D. Still to confirm with QA when the portal test upload runs: that the JSON note type value is "D" (the offline tool's cdnr/cdnur sheets say Debit/Credit; no tool-exported JSON sample with a debit note yet), and what to do with debit notes uploaded before D-118 (they have no class; a CA decides whether to re-upload them).
- **UQC for uploaded units (R1-M7 slice 3).** The unit text from the file is used as typed, upper-cased; the match to the portal's UQC list needs a CA / GST expert check (units not on the list are flagged in the build).
- **A-01 and the paisa (issue #529, D-124):** a difference of `filing.tax_diff_tolerance` (0.01) or less per line is an info finding and needs no acceptance to export (CEO decision); a bigger one stays a warning needing the CA's acceptance. A human CA should still confirm the paisa treatment before production.
- **Tax difference tolerance (R1-M7 slice 4).** A-01 reports any difference between taxable value x rate and the tax columns, including a paisa of rounding. Whether the return should tolerate a paisa per line, and which figure it carries, is a CA question (CA-2); until then the finding is a warning marked needs CA check.
- **Negative B2CS (R1-M7 slice 4).** C-12 reports a negative B2CS row as a block-level finding while refdata `gstr1_offline.allow_negative_b2cs` is false; QA open item 3 decides whether the offline tool accepts it.
- **Unit on export (R1-M8 slice 1).** C-18 blocks a line whose unit is blank (read as NA) or not on the portal's UQC list, with no guessing. A CA mapping of common units (for example a typed "PCS" or "Nos") to portal codes would let these pass; until then the user fixes the unit in the upload.
- **B2CL, CDNR and CDNUR layout in the JSON (R1-M8 slice 3).** The only real file we hold has none of these tables, so they are written with our best recollection of the GSTN field names (not checked against any file or schema; CDNUR `typ` and `pos`, no `inv_typ` or `rchrg` on B2CL and the flags on notes are guesses) and the same system flags as B2B. A second tool-made sample (or one more test file with one of each, after T1 to T4 pass) settles it. Also unverified: `desc` is left out of HSN rows, `fil_dt` is left out, and a quarterly or IFF file is not rendered until a QRMP sample exists.
- **Snapshot retention and erasure (R1-M8 slice 2).** Snapshots refuse delete for every role, which is right for a filed return. What happens to them when a business closes its account or asks for erasure (a statutory retention period against the right to delete) needs a decision, with the CA and counsel, before launch.
- **B2CL, CDNR and CDNUR layout in the JSON (R1-M8 slice 3).** The only real file we hold has none of these tables, so they are written with our best recollection of the GSTN field names (not checked against any file or schema; CDNUR `typ` and `pos`, no `inv_typ` or `rchrg` on B2CL and the flags on notes are guesses) and the same system flags as B2B. A second tool-made sample (or one more test file with one of each, after T1 to T4 pass) settles it. Also unverified: `desc` is left out of HSN rows, `fil_dt` is left out, and a quarterly or IFF file is not rendered until a QRMP sample exists.
- **Export files kept and orphaned (R1-M8 slice 4).** Export files live in the `exports` area with no expiry, next to their snapshot. Whether they should expire (the snapshot rows can regenerate them) belongs with the retention question above. A crash between storing the files and the commit leaves files no row points to; they are small and keyed by a snapshot id that never committed, and a sweep that lists the area against `filing.export_files` can remove them when it is worth building.
- **Download entitlement (R1-M8 slice 4).** Update 2026-11-17 (D-074): R1 opens it for everyone with `plans.FREE_FOR_NOW`; the rest of this line describes the closed default that returns when that is removed. Until M9 (payment) sets `entitlement.set_check`, downloading is closed everywhere except local and test runs. The demo works because it runs with PLATFORM_ENV=local.
- **Filing a return we did not export (R1-M8 slice 5).** A return marked filed with no export, or with a different file from the one we made, is locked only with a reason, and the lock snapshot says what differs. Whether the CA wants the flag shown on the CA pack and how they want a locked return with such a flag to be reviewed is open. A skipped IFF cannot yet be marked filed (L5-6).
- **Portal upload guide, steps to confirm on the live portal (R1-M10).** The guide on the return page follows GSTN's "FAQs and User Manual: Returns Offline Tool" (sections 9 and F; the PDF prints no version or date), because no thread can reach the portal. Steps shown with a "Not checked" mark, to confirm during the portal test (T1 to T4): (1) the year, quarter and period lists and the extra screen for quarterly filers; (2) the wait of "a few minutes" and the In progress status after upload; (3) the "Processed with error" status, the Generate error report link and the 15-minute wait; (4) where the Generate GSTR-1 summary button sits; (5) signing with DSC or EVC, and which one the business can use; (6) the 5 MB limit per file, which the manual states but our own `gstr1.portal_file.max_bytes` keeps provisional; (7) the quarterly sentence in step 4, to be read at the portal test with the QRMP quarter label. Not marked, but also only from the manual: the menu path (Services, Returns, Returns Dashboard), the Prepare offline button on the GSTR-1 tile, Choose file and Open, and the 5 MB limit per file. If the live portal differs, change the wording in `web/src/screens/filing/PortalGuide.tsx` and remove the mark.
- **GSTR-3B portal-entry guide, steps to confirm on the live portal (R1-M8b W5c).** The page `/b/{id}/filing/{instance}/portal-guide-3b` follows mock `w3bg` and the shape of the GSTR-3B form in utility V5.8; no thread can reach the portal, so every step is marked "Not checked" until the portal test: (1) the Returns Dashboard route and period choice for a monthly and a quarterly filer (the quarter's period string is also open, see the worksheet item above); (2) that the outward figures on the portal follow the filed GSTR-1, so they should match Table 3.1(a); (3) where Table 4 is entered and which rows the portal fills itself; (4) that the portal works out the cash payable and the order of payment; (5) submit with signature or OTP. If the live portal differs, change `GUIDE_3B_STEPS` in `web/src/screens/filing/Portal3bGuidePage.tsx` and remove the mark. The page is not yet linked from the worksheet screen; the web thread adds that link with the screen.
- **GSTR-3B worksheet (R1-M8b), CA items.** The worksheet is numbers to check and enter on the GST portal, never a filing; each figure resting on one of these is flagged "to be confirmed" in the product. (1) Credit notes are taken off 3.1(a) by default (GF-22); debit notes are added (D-118). (2) Marketplace sales and TCS in 3.1(a) and 3.1.1 are R1b; 3.1.1 says "Check on the GST portal". (3) Composition and UIN buyers in 3.2: the build has no buyer type, so those columns are zero with a flag until the CA says whether and how to ask for it. (4) Quarterly entry: the utility takes months only; whether the portal fills a quarter's Table 3 from GSTR-1 plus IFF, and the exact period string (GF-26); until answered a quarter worksheet is "numbers to check". (5) Table 3 lock scope and start period, and GSTR-1A corrections (GF-23). (6) Row labels and Table 4/5 codes come from utility V5.8 and must be checked against the live portal (GF-24). (7) "3.2 must not exceed 3.1(a)" is the utility's rule; it is a warning here, not a block (GF-28). (8) A real utility-exported 3B JSON is needed only if a 3B JSON is ever built (outside R1). (9) Pankaj: the worksheet uses the same payment gate as the GSTR-1 file (GF-29); that reading is the Product Owner's assumption, and `FREE_FOR_NOW` opens it today.
- **Rows at a 0% rate in the 3B worksheet (R1-M8b).** The build has no nil-rated or exempt split, so a row at a 0 rate stays in 3.1(a) with a flag. Whether it belongs in 3.1(c) is a CA question; 3.1(c) and (e) show zero until uploads build them.

- **GSTR-1 checks not built: C-08, C-14, C-15 (LLD-5 §6, decided 2026-11-18).** C-08 (data in a table while Table 13 is empty): Table 13 is deliberately not in the R1 file (`NOT_IN_FILE` in `export_model.py`), so the check would always block; it waits for R2 own invoicing, which issues the documents Table 13 lists. **Superseded 2026-11-19 by `docs/TABLE13_SPEC.md` (D-099, proposed): Table 13 and C-08 are specified for R1 from confirmed rows, and the build is a separate PR.** C-14 (a product rate on a line is not confirmed): uploaded rows carry no link to a catalog product, so there is nothing to look up; it waits for R2. C-15 (return near the point it can no longer be filed): the refdata key `filing.unfileable_warning` does not exist and the GC-24 section citation is an open GST-expert item (LLD-5 open item 7); we do not invent the period. C-06 (return not open) stays an export gate reason, not a finding.
- **C-17 rounding and cess (LLD-5 §6, R1-M8 follow-up 1).** The check compares each tax head with round half up of taxable value x rate (IGST at the rate, CGST and SGST each at half of it), as the spec's golden example does (1,339.39 at 9% gives 120.55). The spec says nothing about cess, so cess is not compared. Which figure the return should carry (ours or the tool's) is CA-2; until it is answered the finding is a warning marked for the CA.
- **Emulator: resolved 2026-11-28, two items left for the first staging apply (D-130, #498).** The emulator was built and run: `make emulator-smoke` passes 19 of 19 and the practice `terraform apply` of `infra/envs/emulator` passes (94 resources). Left to check on real AWS: (1) that the function module's india-only Deny does not refuse CreateFunction for our VPC functions (the emulator refused it because it leaves `aws:RequestedRegion` out of its check; we expect real AWS to include it); (2) `app.zip` is about 43 MB against Lambda's 50 MB direct-upload limit, so the deploy will need an S3 upload once it grows past that. Also not yet tried: the emulator's Docker build on Pankaj's machine (needs about 14 GB of memory for Docker).

## R2-M2 purchase invoices (2026-11-18)
- **Photos and scans are typed in, not read (needs Pankaj, D2).** Until a picture reader is chosen and switched on (Bedrock approval and the AWS console check, or an OCR container, D-077, D-078), a phone photo or scanned bill gets a blank draft and the business types every field. The review screen and the confirm path are the same when a reader is later switched on; only the draft's prefilled values change.
- **Purchase permissions.** The routes reuse `uploads.create` and `uploads.view`. The roles matrix lists "Post purchase bill" for more roles (and "cost data" hidden from sales and viewer). Whether purchases get their own permission, and which roles see purchase costs, is for R2-M3 and R4; no cost field is shown to a role beyond what uploads already allow.
- **Duplicate rule for supplier invoice numbers.** The same supplier GSTIN, financial year and number (case and spaces folded) cannot be confirmed twice. Whether a supplier's number can legitimately repeat inside a financial year is a CA question (with CA-5).
- **Product names.** The reader returns no item description, so names are typed on the review. Reading the description column is a later reader change.
- **Files expire, records do not.** The raw purchase file follows the `uploads` area's expiry; once purged, a confirmed purchase still shows its values and the draft it came from, but not the paper. Whether purchase papers must be kept longer is a CA and retention question.
- **Web screens (R2-M2).** `/b/:id/purchases` (upload, business-type prompt, what waits) and `/b/:id/purchases/:draftId` (review) are built behind the invoicing flag, from the routes' own shape, not checked against mock v13 pixel by pixel. The new-item form has no cess switch yet (a new item is created with no cess), and the existing-product list shows the first 100 active products only.
## R2-M1 (business type)

- **Business type before R2 invoicing: decided, and reversed.** It is an optional multi-select that never blocks (CEO, 2026-11-18, D-095, which supersedes D-080). The web screens move to it in the follow-up web PR; until then the old prompts can still show, but the server no longer answers `business_type_required`.
- **Free text for "Other".** Not built. Add a short text field only if the CA or Pankaj wants it.
- **Migrator role must bypass RLS (check before the first RDS deploy).** The business-types backfill (and any later data migration on a FORCE RLS table) updates zero rows for a role without BYPASSRLS, silently. Migration `202611191400` logs a warning for such a role; it cannot refuse, because the CI migrator is one and the rows are invisible to it. Confirm what the real RDS migrator role is, and that it can bypass RLS, before the first deploy; if it cannot, run the backfill as a role that can.
- **Dropping the old column and the one-word alias.** A later migration (destructive-migration approval from a named human needed), after the web app has moved.
- **Plan choice by type.** The price list differs by business type (filing-only against invoicing). R1-M9 is a placeholder with "free for now", so nothing maps type to plan yet; that mapping is for the payments milestone.
- **Changing the type later.** Allowed at any time with an audit row. Whether a change after sales invoices exist should warn or be refused is not decided; it matters only once R2 invoicing exists.

## R2-M3 (catalog and stock ledger)

- **Negative stock (D-012) is only partly answered.** Pankaj's rule is that a sale at zero stock shows "no stock" and is never blocked, so the ledger lets the balance go below zero. Whether a stock adjustment, a marketplace deduction or a role-limited case should ever refuse is not decided; today nothing refuses.
- **Who may correct stock.** Adjustments and reversals use catalog.edit, so owner, admin and billing can make them; the CA can only read. A stricter rule (owner and admin only, or a reason list) is a product decision, not built.
- **Costing.** Each purchase line can store its price per 1 qty (`unit_cost`), but no average cost, margin or profit is computed. The costing policy is an approval gate (CLAUDE.md) and stays open.
- **Locations.** One stock pool per business. Warehouses or shops (DOMAIN_MODEL's InventoryLocation) are not built; adding one later means a location column on the ledger.
- **Returns and credit notes.** A sales return is not stock-in by itself (BUSINESS_RULES §4). Nothing posts it yet; R2 has no returns milestone.
- **Archived products.** A product that is archived can still receive stock and be adjusted (stock arrives whatever the catalog says). Whether a purchase should offer to restore it is for the M2 review screen.
- **A second purchase for the same line.** `(source_id, source_line_id)` is the once-only key. If M2 lets a business change a confirmed line, the change must be a reversal plus a new receipt, never an edit; M2 owns that flow.
- **Web.** M3 ships the server and the interface. The stock screen, the "no stock" notice and the set-price step come with the web milestones on mock v13; the R1 product screens do not change yet.

## R2-M4 (sales from the catalog, with stock)

- **Practice invoices and stock: decided.** They take stock out like any other (CEO, 2026-11-18) and their movements are tagged `is_practice`, so a trial can be filtered or reversed (D-082). Still open: whether a business needs a one-step "undo all practice sales" action; today each is reversed by hand.
- **Returns and cancellations.** Credit notes (D-116), cancelling an invoice (D-117) and debit notes (D-118) are built (#456). A tax-only debit note for a wrong rate is not offered; a CA should say whether sellers need it. GST CA expert answer v2 (team/program-lead/ca-cancel-credit-note-answer-v2.md, 2026-11-26): (1) SETTLED, the s.15(3)(b) discount reason has no notified start date, so it stays off; add it with its date once notified. (2) The GSTR-9 limb of the s.34(2) time limit: a hint is acceptable at go-live (JUDGEMENT); still to build, an optional "GSTR-9 filed on" date per FY that hard-blocks later notes for that FY. (3) SETTLED, the CDNR / CDNUR (original B2CL) / B2CS mapping is right; the B2CL limit is tested on the original invoice with that period's limit. Credit notes on export invoices must go to CDNUR (EXPWP/EXPWOP), but export invoices are not built, so none can exist yet. A credit note netted into B2CS can make a negative B2CS row: whether the portal accepts it is unconfirmed (QA). The filed-invoice case (credit note or amend to nil under s.37(3)) needs a human CA.
- **Services and non-stock items.** Every catalog product is treated as stock-tracked, so a service line shows "no stock". A "does not hold stock" flag on a product is not built; it would also need a rule on what finalize does for it.
- **Stock check at finalize time.** `no_stock` and `low_stock` are computed from the ledger when the draft is saved or previewed and again at finalize; two invoices drafted before either is finalized can together sell more than is held. That is allowed by design (never block) and the balance simply goes negative.
- **Quantity range.** Sales quantities are numeric(18,3) and the ledger numeric(15,3); a quantity above the ledger's range fails finalize with `quantity_invalid` instead of a database error. No real invoice reaches it.
- **Zero price.** A catalog product can have a 0.00 selling price (R1 allowed it). It warns `price_zero`; refusing it is not decided.

## R2-M5 (finalize and invoice PDF)

- **Live invoice template.** The `invoice-document` template prints the Rule 46 fields from `team/gst/document-fields.md` so far as the stored document has them, but only as a practice page. A live "Tax Invoice" template needs the CA's approval of the fields and wording (D-010) and is refused until then. Fields the document does not carry yet (for example a signature block, "E&OE", e-invoice IRN/QR, bank details, terms) are not printed; whether they are required or wanted is open. Since D-112 (#450) the practice page also prints MRP, a tax summary by HSN and rate, "Original for Recipient", the seller PAN and an "Authorised Signatory" block. For the CA before live use: (a) does a PDF shared on WhatsApp count as issued electronically, so no signature is needed (Rule 46 proviso)? (b) is the per-line component split plus the HSN summary the right reading of Rule 46(l), (m)? (c) are batch number and expiry date needed on cosmetics invoices? (d) a discount agreed after supply (s.15(3)) cannot reduce the invoice's taxable value; the Rs / % line discount assumes it was agreed at supply; (e) exempt or nil-rated lines: "Bill of Supply" or a combined title?
- **Charges on the page.** The document stores the charges total and the charge labels, not each charge's amount, so the PDF shows one row with the labels and the total. Per-charge amounts would need a stored breakdown.
- **Download screen.** There is no web screen yet for "Download PDF" on a finalized invoice; the API is built and tested (D-083). Which screen carries it is for the web milestone.
- **Auto-queue at finalize.** The PDF is generated when asked, not at finalize. Queueing it at finalize would give the user a ready file sooner at the cost of a render per invoice; not decided.
- **Reprints.** Every reprint reads the stored document, so it matches the first one. Whether to keep each generated PDF as a dated record is not decided.
- **Renderer tests need the built task.** They skip unless `RENDERER_TASK` points at an unpacked renderer zip. The new template's tests, which need no native libraries, were run with `RENDERER_TASK` set to the source folder; WeasyPrint rendering of the new template runs only in CI's `renderer` job and has not been run locally.

## R2-M7 (invoicing plan)

- **Do practice invoices count toward the 10 free ones?** Built as yes (D-086): with live numbering off every invoice is practice, so otherwise the limit could never apply. The cost is that a business that tries the product with practice invoices uses its free ones. The alternative (count only live invoices) makes the plan inert until the CA confirms numbering. Pankaj or the CEO to confirm.
- **Wording for the 11th invoice.** The BRD says only "first 10 invoices free". The refusal text and the "Choose an invoicing plan" prompt are ours and need Pankaj's wording, plus the web screen (not built).
- **Proration formula.** The preview credits the unused part of the current period and starts the new plan's full price now. A provider may prorate differently (Razorpay's proration support is unknown); confirm with the provider (D3) before the figures are shown as a charge.
- **Which plan is the business on?** Nothing stores a purchased plan yet (no payments). The check hook `entitlement.set_invoice_check` is where the provider integration will say so; until then the preview takes the current plan and days left as inputs.
- **GST on our fee** is not computed anywhere (D6).
## R2-M6 monthly and quarterly files (2026-11-18)
- **Purchase register is our own format.** It is not a GST portal file and no portal sample exists for purchases; it says `portal_file: false`. If Pankaj or the CA wants a specific layout (for example the GSTR-2B reconciliation or a books import), that is a change to `build_register`.
- **Input tax credit.** Purchases are listed as the business confirmed them. Eligibility of credit, reverse charge on purchases, and a purchase from an unregistered supplier are not decided here (CA question, with CA-5).
- **GSTR-1 JSON for sales is the return's own export.** The monthly files do not remake it. A business sees the two together only through the response's list of return instances; a one-button bundle that triggers the GSTR-1 export too is a screen decision.
- **Web screen (built).** `/b/:id/period-files` (owner, admin, CA; behind the invoicing flag): choose a finished month (a quarter too, for a quarterly filer), make the files, Download on each; earlier files get fresh links on request. The "button enabled only once the period has ended" rule is the server's; the screen offers only finished periods.
- **Large periods.** (cap now 10,000, see below) A period with more than `filing.period_files.max_rows` rows of any kind is refused with `period_too_large`; the files are made inside the request, not a job. A job would be needed for bigger businesses.
- **Workbook bytes.** The workbook is not byte-for-byte reproducible (the zip carries its own write times), so repeat requests return the stored file by fingerprint rather than rebuilding it.
- **Purchases are placed in a period by invoice date (CA question).** Whether input tax credit follows the invoice date, the date received or the date the business confirmed it is for the CA sheet; the workbook says it does not decide ITC. A purchase confirmed late for an exported month makes a new export (the old stays, insert-only); the screen shows the newest first.
- **Cap lowered to 10,000 rows per kind (Staff review of M6, S1).** Files are still built inside the request; 50,000 was never measured. `filing.period_files.max_rows` is now 10,000 until someone measures the API Lambda's time and memory on a real large month, or generation moves to a job. A month above the cap is refused with `period_too_large`.
- **Download rule checked first (S2/S3).** The plan check runs before anything is built or stored, so a refusal leaves no objects behind.
- **Excel text stays text (B1).** Every text cell is written as a string cell, so a supplier name or document number that starts with `=` is shown as text, never run as a formula.

## R3-M1 and R3-M2 per-period gate and file button (2026-11-18)
- **"The filing period has started" is taken as "the period has ended".** There is no separate portal date for when filing opens in refdata, and none is invented: the button opens the day after the month or quarter ends. If the GST portal calendar shows a different opening day, add a dated refdata key and the gate reads it. Needs the portal calendar (Pankaj's screenshot, already open).
- **Due dates stay "Check on the GST portal"** until the refdata row in force is confirmed.
- **Who may confirm.** Owner, admin and CA (`returns.prepare`) can confirm the two checks and press the button; billing cannot. Confirm with the EM whether the CA should be able to attest that all invoices are in the portal, or only the owner and admin.
- **Staleness is strict.** Any change to the period's posted sales, purchases or practice rows after a confirmation makes it stale and the business confirms again. This may feel strict for a late purchase; it is the safe default until a CA says otherwise.
- **Who is gated.** Only a business that has chosen a business type (distributor or retail) is gated on the GSTR-1 export; a seller with no type files as in R1. Revisit if marketplace sellers should confirm too.
- **Not in this slice.** Platform files combined for sellers on both (R3-M4), GSTR-1 from finalized invoices (R3-M3) and return assignment, lock and mark filed for live invoices (R3-M5) are other slices.

## R3-M4 platform files in the gate (2026-11-18)
- **Rule built.** A business that sells on Amazon, Flipkart or Meesho (chosen in Business setup) also needs, for every month of the period, each platform's files (all report types its readers need) or a "none this month" note. It is read from uploads, not attested, and closes the button with `platform_files_missing`. A business that sells only here is not asked.
- **Tested end to end.** `imports/tests/test_coverage_postgres.py` uploads a made-up Amazon zip through the real readers and shows the gate stop asking for it and the button open; the no-sales note path is in the filing gate tests.
- **Combining.** The gate decides when the file may be made. How platform rows and our own invoices are merged into one GSTR-1 stays with the return build (R3-M3, Staff 2 (4)); nothing here merges data.
- **Platform files the readers do not cover** (a platform not among the three) cannot be asked for; the gate says nothing about them.

## R4-M1 and R4-M3 team members by invitation (2026-11-18)
- **The server side already existed.** Invitations (hashed single-use tokens, expiry, accept by email, member list, role change, deactivate, audit) were built under LLD-2 and are tested; this slice adds the route-permission test and the token-never-logged test. See `docs/INVITATIONS.md`. The web screens for them are the next step (web thread).
- **Invite links stay mail-only (CEO, 2026-11-18).** No copy-link option.
- **`GET /b/{id}/returns` now needs `returns.view` (CEO, 2026-11-18)** (owner, admin, CA, like the other returns routes); billing no longer reads the list, and the web hides the filing page and home link for billing. The route-permission test allowlist no longer has it.
- **Other no-permission reads.** `home`, `profile`, `filing-profile` and `channels` are readable by every active member by design; each is still refused to a non-member.

### R4 end-of-release batch for Pankaj (2026-11-18)
Three things only Pankaj can settle; none stops the build.
1. **Invite emails need SES, which is real-AWS gated.** Invite links are mailed (CEO: no copy-link). Locally and in tests the mail is recorded, not sent. Production sending needs SES production access, a verified sending domain and the product name/support contact (all release blockers already listed below). Until then a team member cannot actually receive an invite. Recommendation: do this with the go-live prep, not before.
2. **Token lifetime and limits.** A link lasts 7 days (`INVITE_EXPIRY_DAYS`), is single use, and a resend kills the old link; 20 invite mails per business per day. Both are product values, not tax rules. Recommendation: keep 7 days and 20 a day for launch; change only if real owners ask.
3. **Role change rules as built.** Owner or admin changes a member's role between owner, admin and billing; only an owner may touch an owner; the last owner cannot be demoted; a CA's role changes only through a new invite (Product Owner rule RM-4.2); deactivate and reactivate need a reason; a deactivated person rejoins by reactivation or by accepting a new invite, which restores them with the invited role. Question: is it right that an admin may promote someone to admin? Recommendation: yes, keep.

## One active session per user (2026-11-19)

- Confirmation window: the "Yes" must come within 10 minutes of the sign-in (`auth.session_confirm_minutes`, provisional). Owner may want it shorter or longer.
- Support accounts follow the same rule as everyone. A support person signed in on two machines is asked the same question.
- The ended browser is not told at once: its access token (up to 5 minutes) is refused at its next call, and it then shows the session-timed-out screen. Instant sign-out would need a push channel, which is not built.
- Live window (D-093): a session counts as active for this question only if used in the last 30 minutes (`auth.session_live_minutes`, provisional). Someone who leaves a tab idle for 30+ minutes and then signs in elsewhere is not asked; the idle tab is ended and shows the timed-out screen at its next call. Owner may want a different window.
- Sessions that already exist before this release are left alone; a person with two old sessions is asked on their next sign-in only if one of them is still live.

## India-only data (2026-11-18, D-094)

- **API behind CloudFront? Decided (D-096): no.** The API moves to a regional API Gateway custom domain in Mumbai; Terraform and web are changed, nothing applied. What remains for Pankaj: choose the domain, so the sibling name `api.<domain>` and its ap-south-1 certificate can be created. Reasoning kept for the record: CloudFront is global: its edges and regional caches can sit outside India, and the API carries invoices, GST data, the Authorization header and the refresh cookie. Recommended: CloudFront for the public static files only, and the API on a regional API Gateway custom domain in ap-south-1 on a sibling name (`api.<domain>`; the refresh cookie and CORS need adjusting). Alternative: serve the static files from the same regional API, no CDN. CEO and Pankaj to confirm; affects the domain plan and costs a small amount.
- **In-country Bedrock.** Is an in-country Anthropic model profile available in ap-south-1 or ap-south-2 and approved? Pankaj reads it from the AWS console (also open under D-077). If there is none, the picture reader stays off or uses the local OCR only (D-078).
- **Support and developer access from outside India.** The rule covers storage and transfer by the system; whether a person viewing customer data from abroad counts is the CEO's call.
- **Cognito.** Confirm at the first staging deploy that Cognito sends no email of its own and has no region-bound add-on (set `email_configuration` explicitly).
- **Real sample data.** Where does Pankaj's real GSTR-1 zip sit today, and should it live only on his own machine? (Source: Staff 2 India-only audit, findings F1 to F10.)

## Release blockers (not R1 build blockers; Pankaj, 2026-11-17)
These need Pankaj or his CA and do not stop building. Each must be done before production release.
- **CA question sheet** (`team/program-lead/ca-question-sheet-v1.md`, CA-1 to CA-5 above and the platform treatment items): Pankaj takes it to his CA just before release.
- **Our own GST registration and tax invoices for the subscription fees (D6):** with the CA. Payments stay "free for now" (D-074) until this and the payment provider (D3) are done.
- **Payment provider (D3):** when Pankaj says it is ready, remove `FREE_FOR_NOW` (D-074) and connect the provider.
- **GST due dates: RESOLVED 2026-11-26 (D-106, #424).** Dates and the full quarterly GSTR-3B state lists are in refdata, expert_confirmed. Still open: (a) the notification moving GSTR-1 to the 11th / 13th (believed 83/2020-CT) is not on file; the rows cite the portal FAQ Q10. (b) Nothing after about March 2025 has been checked for a change to rule 61; recheck before release. (c) Extensions are added by hand as refdata rows; nobody watches CBIC notifications yet.
- **One test GSTR-1 upload to the portal** (files ready; Pankaj validates after everything is built and merged): sets `gstr1.portal_file.verified` only if the portal accepts it.
- **Real AWS:** P-4 Lambda limit, P-5 paid plan before 2027-01-25 and staging spend approval (`team/ops/aws-requests-before-r1-m11.md`). Emulator testing first (D-075).

## Invoice flow (2026-11-19)
- **OQ-INV-1 (CA):** is an HSN mandatory on every sales invoice for this business, and with how many digits? The server rule stays as built until answered (`docs/INVOICE_FLOW.md`).
- **OQ-INV-2 (owner):** may Create invoice skip the confirmation sheet (r1-invoice-screens I2) while all invoices are practice-only? The v14 mock skips it.

## Table 13 documents issued (2026-11-19, issue #353, D-099 proposed)

Full spec: `docs/TABLE13_SPEC.md`. Answers so far come from the AI CA and portal experts reading government documents, not a registered CA.

- **T13-1 (human CA): do marketplace-issued invoice series count in the seller's Table 13?** Default: no, opt-in per series, labelled "Needs CA check". A marketplace-only seller must tick them or enter their own series, because the portal blocks Generate Summary otherwise.
- **T13-2 (Pankaj's test upload): are `chksum`, system flags and empty `doc_issue` slots required?** Default: omit `chksum`, keep flags, write all 12 slots (as the real tool file did).
- **T13-3 (test upload): which row checks does the portal apply?** Default: our own checks, not claimed as portal rules.
- **T13-4 (human CA): does a quarterly filer's Table 13 cover the IFF months?** Default: yes.
- **T13-5 (human CA): number reuse after cancel; one number under two natures.** Default: never reuse, one nature per number.
- **T13-6 (build thread): does the import keep numbers of zero-value and cancelled marketplace rows?** Check before counting marketplace series. **Answered (build, #358):** no. Zero-value marketplace rows are staged as `skipped_zero` and never become confirmed documents, and marketplace documents are not in `filing.v_supply_lines`, so their numbers are never suggested. A seller adds a marketplace series as a manual row (counted or not). Suggesting them needs the marketplace import to keep those numbers, after T13-1 is answered.
- **T13-7: debit notes, vouchers and challans.** Out of R1; manual rows allowed.

## Ask bot (2026-11-19, `docs/ASK_BOT.md`)
- **OQ-ASK-1 (owner):** may we reuse GST portal tutorial text (store derived chunks, show short passages with attribution)? Terms not read; the bot stays off for customers until answered.
- **OQ-ASK-2 (owner):** allow a paid Bedrock model in Mumbai for generative answers, with a monthly cap (recommend USD 10)?
- **OQ-ASK-3 (EM):** read the AWS console in ap-south-1 and ap-south-2 for in-region on-demand text models, price and access; Bedrock availability is unverified.
- **OQ-ASK-4 (owner):** download the missing pack documents (offline tool guide and JSON schema, registration, payments, e-invoice and e-way bill). Per-topic deep links are verified by the portal expert (`team/gst-portal-expert/URLS.md`, 2026-11-20); a document with no verified row uses the index URL.
- **OQ-ASK-5 (owner):** release placement (recommended: own track with R2), support contact, log retention (90 days), who sees the bot (all members). See the decision table in the spec.

## B2C-large limit and quarterly return periods (2026-11-19, #362)
- **OQ-B2CL-1 (CA or test upload):** the B2C-large limit (Rs 2.5 lakh up to July 2024, Rs 1 lakh from August 2024) is chosen by the return period. How the portal labels a quarterly return period is not stated in the documents; we assume the quarter's last month (a Jul-Sep 2024 return counts as September, so Rs 1 lakh, including a document dated 31 July 2024). Portal behaviour, needs a CA answer or a test-upload check. Low risk: affects only 2024 quarterly returns. Code: `gstr1_period_month` in `filing/periods.py`.

## Decision handling
For each answer, update `docs/DECISIONS.md` with the decision, rationale, trade-offs, and approval status. Do not silently turn assumptions into requirements.
- **Turning live finalize on (CA, then CEO or Pankaj) (R3-M5, D-091):** a second refdata switch `sales.finalize.live` ships `"false"`; turn it on, after `sales.finalize.enabled`, only once the CA confirms the numbering scope (CA-1). Credit-note finalize is still not built (needs the credit-note treatment, CA). **Answered 2026-12-14 (D-154, #690):** Pankaj approved production; both switches are `"true"` from 2026-12-14 by dated refdata rows.
- **R3 remaining (open, no owner decision needed to build):** the period-files page (web/src/screens/periodfiles/FilePeriodPage.tsx) still says locking and marking filed from that page is "Upcoming"; the backend mark-filed, lock and unlock exist (R1-M8) and are used from each return screen, so wiring that page is a web-only follow-up. Live finalize (D-091) stays off; credit-note finalize is not built.

## Blank HSN for B2C when the seller is within the limit (2026-11-19, #344)
- **OQ-HSN-1 (CA):** does Notification 78/2020-CT let a seller up to Rs 5 crore issue a tax invoice to an unregistered buyer with no HSN at all, or only with fewer digits? Built as a warning that says GSTR-1 needs the HSN (D-101). Answers OQ-INV-1 for the B2C case once confirmed.
- **OQ-HSN-2 (CA):** how a blank-HSN B2C line is reported in Table 12 before live numbering is turned on. Today the return blocks it (check C-01).

## Marketplace place of supply (2026-11-19, #345)
- **OQ-POS-1 (CA):** confirm holding a marketplace row when Bill To and Ship To are in different states, and how the user decides it (D-102). Built with Pick the state and a note; no third-party question is asked.
- **OQ-POS-2 (CA or a real file):** does a real Flipkart or Meesho report carry a Bill To column? Today neither does, so the rule applies to Amazon B2B only.

## Quarterly returns and IFF months not marked filed (2026-11-27, #482, #483)
- **OQ-IFF-1 (build, follow-up):** the daily IFF skip job of LLD-5 §8 (`filing.skip_iff`, `platform_ops.filing_due_work`, the `skipped` event and audit row) is still not built. Until it is, a quarterly GSTR-1 counts every IFF month of its quarter that is not marked filed as skipped: its B2B invoices and registered notes are in the quarter's Tables 4A and 9B, and check C-19 warns the owner to mark the IFF filed first if it was filed on the portal (#483). An IFF has no Table 12, so it is no longer reconciled against one (C-07 and C-09 skip it, #482).
- **OQ-IFF-2 (CA): answered 2026-11-27** (`team/program-lead/ca-iff-quarterly-answer-v1.md`). Right for an IFF never submitted; a preview before the due date is fine. Exception: an IFF submitted before its due date but not filed must still be filed, its documents stay out of the quarter, and the quarterly GSTR-1 waits for it. The "submitted" state is built (#489, D-122: the quarter leaves a submitted IFF out and block C-20 waits for it to be filed). The preview label and C-11 counting debit notes against the Rs 50 lakh limit are built too (#507). Still open for the CA: whether a credit note reduces that total (C-11 leaves it out meanwhile). Debit notes are allowed in an IFF (IFF manual 4.2.7).

## Android app (2026-12-05, D-132, `docs/MOBILE.md`)
- **OQ-AND-1 (Pankaj): answered 2026-12-05.** Capacitor wrapper of the web app (D-132 approved).
- **OQ-AND-2 (Pankaj, blocks a Play Store release):** final product name and domain, which fix the Play Store id (`appId`, permanent after the first upload) and `webHost`.
- **OQ-AND-3 (Pankaj, blocks a Play Store release):** Google Play developer account in his name, and an upload key he creates and keeps (never in the repository).
- **OQ-AND-4 (build, follow-up):** a Content-Security-Policy for the packed build (on the web it comes from the Pages worker headers); app icon and splash once the logo is final.
## AI reading of purchase photos and scans (2026-12-07, D-134, #595)
- **OQ-AI-1 (Pankaj): answered 2026-12-07.** Claude Haiku on Bedrock, India-only profile.
- **OQ-AI-2 (Pankaj, at switch-on):** turn on `imports.purchase.ai_reader_enabled` after launch; approves the spend (about Rs 0.70 a bill plus about USD 8 to 10 a month for the endpoint). **Answered 2026-12-14 (#715, D-164):** Pankaj asked for it on; the refdata switch is `"true"` from 2026-12-15, and it reads nothing until a deployed worker sets `BILL_READER_PROFILE` (part 2 of #715, OQ-AI-3).
- **OQ-AI-3 (build, needs the live AWS account):** the India profile id from the Bedrock console (allowlist in `platform_common/regions.py`), its exact price, the Converse size limits, the `bedrock-runtime` endpoint and IAM in Terraform. **Built 2026-12-14 (#715):** `in.anthropic.claude-haiku-4-5-20251001-v1:0` is on `INDIA_PROFILES` in `platform_common/regions.py` (id from AWS's India announcement and a public `list-inference-profiles` listing; Pankaj confirms it in the console), prod sets `bill_reader_profile`, which adds the `bedrock-runtime` interface endpoint, `BILL_READER_PROFILE` on the worker and `bedrock:InvokeModel` on that profile and its Mumbai/Hyderabad model only. Pankaj enables Claude Haiku 4.5 in the Bedrock console (Mumbai) once before deploying; until then a photo gives the blank draft. Exact price and Converse limits still to read.
- **OQ-AI-4 (Pankaj):** a few real supplier bill photos to check reading quality before switch-on (never committed).
- **OQ-AI-5 (product):** own sales invoice scans (R1-M6) still held as `pdf_unclear`; the same reader could fill them later.

## Client view for accountants (2026-12-06, D-135, `docs/CA_WORKSPACE.md`)
- **OQ-CAW-1 (Pankaj, after testing):** turn the client view on in production (a refdata row `workspace.clients.enabled` = true). Try it first with `./demo.sh --ca-workspace`. **Answered 2026-12-14 (#715, D-164):** Pankaj turned it on in production; dated refdata row `"true"` from 2026-12-15.
- **OQ-CAW-2 (PO, later):** pricing for an accountant who looks after many clients (today each business pays its own plan; the CA pays nothing). Not built.
- **OQ-CAW-3 (PO, later):** a CA firm with several staff sharing one client list, bulk actions (export every client's GSTR-1), and due-date reminders by mail or WhatsApp (research feature 8).

## GSTR-2B matching (2026-12-06, #597, D-136, `docs/GSTR2B_MATCHING.md`)
- **OQ-2B-1 (Pankaj): answered 2026-12-07 for `b2b` and `cdnr`** (#609). Pankaj's real October 2026 download was read locally and never committed: every record was read and the parsed totals equal the file's own `cpsumm`. The made-up fixture `portal-shape-102026.json` keeps that shape. Still open: `b2ba`/`cdnra` amendments (none in that file), and what `imsStatus` values other than `N` mean.
- **OQ-2B-2 (Pankaj):** the same month's GSTR-2B Excel download, to add Excel upload.
- **OQ-2B-3 (CA expert): answered 2026-12-06** (`team/program-lead/ca-gstr2b-matching-ims-answer-v1.md`). Rs 1.00 per head is fine as a label; never match IGST against CGST + SGST; IMS wording folded into the screen.
- **OQ-2B-4 (Pankaj, later):** a composition-scheme setting, so the IMS hints can be hidden for composition sellers.
- **Turning it on (Pankaj):** after testing in the demo (`./demo.sh --gstr2b`), a later-dated row of `purchases.gstr2b.enabled` with `"true"`.

## Payments received and reminders (2026-12-06, #599, D-137, `docs/PAYMENTS.md`)
- **OQ-PAY-1 (Pankaj):** turn `payments.enabled` on outside the demo once he has tested it (`./demo.sh --finalize --payments`). **Answered 2026-12-14 (#715, D-164):** Pankaj turned it on in production; dated refdata row `"true"` from 2026-12-15.
- **OQ-PAY-2 (Pankaj, paid):** automatic or scheduled WhatsApp reminders need the WhatsApp Business API through a provider (paid, an external service); not built.
- **OQ-PAY-3 (PO, later):** advance or unallocated payments, one payment across several invoices, and saving a customer's WhatsApp number.
- **OQ-PAY-4 (CA, later):** TDS deducted by the buyer (s.194Q / 194C) shown against an invoice's balance; not modelled.
- **OQ-PAY-5 (Eng, later):** Money owed sums every issued invoice per request with no paging or cache; add a summary table or paging if a business passes a few thousand open invoices.

## Invoice signature (2026-12-06, #601, D-138)
- **OQ-SIG-1 (CA):** CGST Rule 46(q) asks for the "signature or digital signature" of the supplier or an authorised representative. Is a printed picture of a handwritten signature enough on a PDF invoice sent by email or WhatsApp, or only on a printed copy? Kartaa does not claim that the picture is a digital signature under the IT Act, and the blank space for a hand signature stays when there is none. (Rule 46's proviso on e-invoices is not relevant until e-invoicing is built.)
- **OQ-SIG-2 (Pankaj, when he switches it on):** turn `invoice.signature.enabled` on in production with a refdata row after trying it in the demo. **Answered 2026-12-14 (#715, D-164):** Pankaj turned it on in production; dated refdata row `"true"` from 2026-12-15.

## Invoice logo (2026-12-07, #613, D-142)
- **OQ-LOGO-1 (Pankaj, when he switches it on):** turn `invoice.logo.enabled` on in production with a refdata row after trying it in the demo. **Answered 2026-12-14 (#715, D-164):** Pankaj turned it on in production; dated refdata row `"true"` from 2026-12-15.
- **OQ-LOGO-2 (PO, later):** show the logo on the draft preview too, so a seller sees it before finalizing. Left out to keep the preview template unchanged.

## Marketplace payouts (2026-12-08, #647, D-150, `docs/PAYOUTS.md`)
- **OQ-PO-1 (Pankaj):** turn `payouts.enabled` on outside the demo once the Payouts page (part 2) is built and tested.
- **OQ-PO-2 (Pankaj, when there is one):** a Meesho payments file whose Ads Cost, Referral Payments or Compensation and Recovery sheet has data. Those sheets were empty in all seven files, so they are counted but not read.
- **OQ-PO-3 (CA expert):** the GST TCS rate to show as "expected" against sales (the real files charge 0.50% of taxable value while the formula label says 1%), with its notification and start date; and the income-tax TDS (194-O) rate, if any is to be shown.
- **OQ-PO-4 (PO, part 2):** how long to wait before an order with no payment is flagged (spec default 15 days), and the claim window per marketplace from each marketplace's own help page.
- **OQ-PO-5 (Pankaj, when there is one):** a Flipkart settled-transactions file where the non-order sheets (Ads, storage, services, fines, TCS_Recovery, TDS, GST_Details) carry charges worth reading for money. In the five real files only Ads (one row) and GST_Details had rows, so they are counted but not read (#650, D-151).


## Log retention (2026-12-14, #697, D-155)

- **OQ-LOG-1 (Lawyer):** confirm the two periods D-155 relies on (CERT-In 180 days; DPDP Rules 2025 rule 6, one year) and whether rule 8(3) asks for more than logs.
- **OQ-LOG-2 (Staff, then Pankaj for the cost):** CERT-In asks for logs of all systems. Database (PostgreSQL) logs and the AWS account activity trail (CloudTrail) are kept only for AWS's defaults. Scope and price keeping them for the same period.
- **OQ-LOG-3 (answered 2026-12-14, D-158):** the bucket lifecycle deletes uploaded files by age whether or not `retention.purge_uploads.enabled` is on; only the database marker is off. Pankaj chose to delete files only after the annual GST return, so the age is 730 days (#704). The marker rule and the retention schedules stay off: no file reaches that age before December 2028, and the GSTR-9 build is to replace the fixed age.

## Your data and closing an account (2026-12-14, #699, D-156, `docs/ACCOUNT_CLOSURE.md`)
- **Raw marketplace reports** are not copied into the ZIP (the rows confirmed from them are). Whether owners expect the original files back is a product question.
- **Erasure of invoices and filed returns after closing: decided** (Pankaj, 2026-12-14 10:44 UTC): everything is erased on day 30 (part 3). The terms and privacy drafts must say so plainly (owner keeps their own 72-month records).
- **Team approval before erasure: decided** (Pankaj, 2026-12-14): erasure runs at the end of the window by itself; the team emails or calls during it (D-157).
- **Size of the ZIP:** now capped at `account.data_export.max_bytes` (300 MB, `too_large`); splitting by financial year is still open.
- **Free month credit:** stored only. The payments milestone must apply `identity.retention_credits` when paid plans start, and decide whether a credit survives an undo-then-close.
- **Phone numbers of closing owners** are kept in `identity.closure_requests` until erasure; the erase clears the phone and comment and keeps the survey reasons and dates.
- **Database backups after an erase:** RDS automated backups keep the erased rows until they age out (the backup window, `DB_BACKUP_DAYS`). Restoring a backup would bring an erased business back; RUNBOOK's restore steps must re-run the erase for every `identity.closure_requests` row with `erased_at` set. Whether the privacy policy names the backup window is Pankaj's/the lawyer's call.
- **S3 old versions after an erase:** kept until each area's noncurrent-version lifecycle (at most 30 days); the worker has no right to delete old versions.
- **Erase schedule:** `account-closures` ships disabled like `due-reminders`; it must be enabled in the same change as `account.closure.enabled`.
- **Delete my login (part 4, D-163):** the user row is kept, anonymised, because invoices and audit rows name it. Pending invitations sent to the old email are not cancelled; accepting one later needs a new sign-up. Whether an owner whose business is still `closing` may delete their login before day 30 is built as no (they wait for the erase or undo); Pankaj may change it.
- **Upload purge**: the bucket deletes raw uploads by age (730 days since D-158, #704); the database marker rule `retention.purge_uploads.enabled` is still false. See OQ-LOG-3.


## Annual return, GSTR-9 (#706, `docs/ANNUAL_RETURN.md`)

- **OQ-AR-1 (human CA, before paid launch):** the GSTR-9 table mapping (Tables 4A, 4B, 4I, 4J, 6A, 7, 9 payable, 17). The GST CA expert agreed it on 2026-12-14, but the GSTR-9 form and its instructions are not in the documents on file, so it stays provisional (`annual.MAPPING_STATUS`).
- **OQ-AR-2 (Pankaj or a human CA):** the text of Notification 15/2025-Central Tax (GSTR-9 not required up to Rs 2 crore, from FY 2024-25) and 16/2025-Central Tax (table changes). Both are known from tax-firm summaries only; `annual.gstr9.exempt_turnover_limit` is provisional and the screen says it is not checked. The CBIC notification site could not be read from the build environment.
- **OQ-AR-3 (GST CA expert):** which GSTR-9 tables are optional for the year being prepared. Not in the documents on file, so no table is labelled optional.
- **OQ-AR-4:** the GSTR-9 offline tool's JSON or Excel layout. Not in the portal pack or on the public pages reached; v1 makes no file. Above 500 Table 17 rows the portal needs that tool.
- **OQ-AR-5 (answered, Pankaj 2026-12-14):** uploaded files for a year are deleted 30 days after the annual return due date, only once the customer has recorded the year's outcome; files with no outcome stay under the two-year rule (#704). Built in part 3 (D-162, `docs/ANNUAL_RETURN.md` section 8): the switch `annual.uploads.delete.enabled` ships on and does nothing while `filing.gstr9.enabled` is off.
- **OQ-AR-6 (Pankaj, when he turns GSTR-9 on):** the hold cannot keep a file past the bucket's two-year age rule (D-158). If a seller with an open notice needs longer, the age rule needs an exception for held years, which is not built.
- **OQ-AR-7 (ops, first staging or production run):** `annual_file_cleanup` lists and deletes objects in S3; it is tested against the local object store and a stand-in S3 client only, not against a real bucket.


## Legal pages (#718, `docs/LEGAL_PAGES.md`)

- **OQ-LEGAL-1 (Pankaj, BLOCKS THE PUBLIC LAUNCH):** the operator details on `/privacy`, `/terms` and the landing footer are stand-ins he gave on 2026-12-14 for the invited test launch ("just a placeholder details for now. Should be finalised before actual launch"): operator name and address (3YP Solutions, Sohna), Grievance Officer (Pankaj Kumar, Founder), courts (Sohna, Haryana). Before Kartaa opens beyond invited customers he gives the final ones (they depend on the legal entity he chooses with a CA) and `OPERATOR` in `web/src/screens/legal/legalContent.ts` and `legal_entity` in `landing/site.config.json` are changed together. Remind him when a go-live date is set.
- **OQ-LEGAL-2 (human lawyer, before the paid launch):** review both pages. Points written without a lawyer: the liability limit (fees of the last 3 months, or Rs 1,000), "if we close a business, the same 30 days to download", erasing invoices on day 30 at the customer's instruction while the customer still owes CGST section 36 record keeping, whether courts at Sohna can be named as exclusive, the DPDP Act wording, and whether sign-up needs a recorded consent (today it is a sentence with links; nothing is stored beyond the sign-up itself).
- **OQ-LEGAL-3 (Pankaj, before paid plans):** prices, GST on our fees (only after the operator has a GSTIN), the payment provider, and the refund rules are deliberately not on the terms page. It promises 30 days' email notice of prices and payment and refund terms. They are added, with the provider named in the privacy policy, in the change that starts paid plans.
- **OQ-LEGAL-4:** the pages are the app's own routes, so a page that leans on a switch (list in `docs/LEGAL_PAGES.md`) must be edited in the same change that turns that switch off or on.

## GST notifications 2025-26 (#720 to #723, D-166)

- **OQ-NT-1 (human CA):** does a credit note issued on or after 1 Nov 2026 for a discount on a sale made before that date reduce value under the new s.15(3)(b)? Finance Act 2026 has no transition clause in the extract on file, so Kartaa offers the discount reason only on invoices dated from 1 Nov 2026 (`credit_note.discount_reason.enabled`, provisional).
- **OQ-NT-2 (human CA):** marketplace and bank-funded discounts (Flipkart cash back, Meesho price adjustments, Amazon promos) on sales from 1 Nov 2026. A seller-funded discount with a credit note now reduces value; one funded by the bank or the marketplace is still consideration under s.2(31). Kartaa keeps holding these rows (`imports.cashback_treatment` = `hold_until_seller_confirms`).
- **OQ-NT-3 (Pankaj):** the goods rate notifications 9/2025-Central Tax (Rate) and 9/2025-Integrated Tax (Rate) and the one that removed 28% from 1 Feb 2026 are not on file, so the `gst.rate_values` rows still cite summaries. Download them for the CA expert to check.
