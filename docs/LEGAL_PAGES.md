# Legal pages: privacy policy and terms of use (#718, D-165)

`/privacy` and `/terms` are public routes of the web app (`web/src/screens/legal/LegalPage.tsx`), shown in the
signed-out frame like `/help`. The text is plain data in `web/src/screens/legal/legalContent.ts`; nothing is fetched
and nothing is stored. In production any path without a dot is served the app (`infra/modules/cdn/viewer_request.js`),
so the landing page's footer links work without a routing change.

Links to them: the landing footer (`privacy_url`, `terms_url`, `legal_entity` in `landing/site.config.json`; the build
check fails without them), the foot of every signed-out screen, the required box on the sign-up form ("I agree to the
Terms of use and Privacy policy", D-192), and the foot of the app's sidebar.

## Who wrote them and what they are not

Drafted by the project's legal check (2026-12-09 to 2026-12-14), with the GST expert's review of the tax wording.
They are not a lawyer's work. A lawyer reviews them before the paid launch (OQ-LEGAL-2).

## The operator details are stand-ins

Pankaj gave them on 2026-12-14 for the invited test launch (the name became 3YP Labs on 2026-12-26, D-182) and will finalise them before the public launch
(OQ-LEGAL-1, a launch blocker): 3YP Labs, A92, Park 5, 1st Floor, Signature Global Park 4&5, Sohna, Haryana
122103; Grievance Officer Pankaj Kumar (Founder), support@kartaa.co.in; courts at Sohna, Haryana. They live in
`OPERATOR` in `legalContent.ts` and in `legal_entity` in `landing/site.config.json`; a unit test keeps the two equal.

## The pages say only what is switched on

Each of these sentences is true because of a production switch or setting. Change the sentence in the same change
that changes the switch.

| Sentence | Leans on |
|---|---|
| Closing a business from Settings, 30 read-only days, erase on day 30, the three emails | `account.closure.enabled`, the `account-closures` schedule (D-157, D-160, D-164) |
| Download everything as one file | `account.data_export.enabled` (D-156) |
| A team member deletes their own login | both switches above (D-163) |
| Uploaded files deleted after two years | `upload_retention_days` = 730 (D-158) |
| Files of a year deleted 30 days after the annual return due date once recorded, two emails, keep-my-files | `filing.gstr9.enabled` (D-162, D-164) |
| Logs kept one year | log retention 365 days (D-155) |
| Database backups up to 35 days | `DB_BACKUP_DAYS` (1 on the AWS Free plan, 35 by default; "up to 35" covers both) |
| AI bill reader: Claude on Amazon Bedrock in India (Mumbai or Hyderabad) | `imports.purchase.ai_reader_enabled`, the India inference profile (D-134, D-164) |
| Logo, signature picture, UPI ID, bank details (#990, D-233), payments recorded as received | `invoice.logo.enabled`, `invoice.signature.enabled`, `payments.enabled` |
| Kartaa does not email or message your customers | D-140 (send from the seller's own apps) |
| Support requests raised in Kartaa: kept with the business, erased with it, kept without name after Delete my login | the support requests feature (#812, D-189), `identity.erase_closed_business` |
| Zoho Mail named in section 6, in India | the MX records of kartaa.co.in (`root_mx` in `infra/envs/prod`) and the Zoho account, made at zoho.in |
| Due-date reminder emails that can be turned off | `filing.due_reminders.enabled` (D-143) |
| Tips and offers emailed only to people who agreed, stopped in Settings; the record of what was agreed | the boxes at sign-up, Settings › Tips and offers, `identity.users.tips_opt_in`, `identity.consents` (D-192) |
| Free for now, nothing charged | D-074; no payment provider |

Not on the pages on purpose: prices, the GST rate on our fees, a payment provider and refund rules (OQ-LEGAL-3), and a
GSTIN lookup provider (none is used, #249).

## Changing the text

Edit `legalContent.ts`, change `OPERATOR.updated` and `OPERATOR.version` to the day the change goes live, add that version
to the end of `TERMS_VERSIONS` in `app/src/app/modules/identity/service/consent.py` (each sign-up stores the version it
accepted; `tests/tools/test_consent_wording.py` fails when they differ), and for an important change email
business owners first (the pages promise it: before it takes effect for the privacy policy, 15 days for the terms).
