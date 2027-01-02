# Pop-ups before an on/off setting changes

Every on/off setting asks before it changes, in both directions (#811, D-185). The pop-up says what the person gets or
loses, what stays the same, and has a way back that changes nothing: Go back, the ×, Escape or a click outside.

- The pop-up: `web/src/kit/ConfirmChange.tsx`.
- The words: `web/src/screens/settings/changeTexts.ts`. Each sentence says what the code does, so change it in the same
  change as the behaviour.
- The tests: `web/tests/unit/confirmChange.test.tsx` (each setting, and that going back sends nothing) and
  `web/tests/e2e/settings-confirm.spec.ts` (fits a laptop and a phone).

| Setting | Where | Asks when |
|---|---|---|
| Invoicing | Settings, Invoicing on or off | on, off (#814, D-186) |
| Round off | Settings, Round off | on, off |
| Stock | Settings, Stock | on, off |
| Reminder emails | Settings, Email reminders | on, off |
| Tips and offers | Settings, Tips and offers | on, off (#833, D-192) |
| Two-step sign-in | Settings, Two-step sign-in | on (before the code to scan), off |
| Live numbering | Settings, Invoice numbering | on; it can't be turned off |
| Support access | Settings, Support access | given, what support can see changed (D-195), ended |
| Payment QR code | Settings, Payments | a UPI ID is filled in where there was none, or emptied; changing one UPI ID to another doesn't ask |
| Bank details | Settings, Payments | every save, with the details to check, because a wrong digit sends a buyer's money elsewhere; removed (#990, D-233) |
| Marketplaces and own sales invoices | Settings, Marketplaces you sell on | any tick added or removed, once for the whole save |
| Logo, signature | Settings, Invoice logo and Invoice signature | removed; adding one already takes a chosen picture and Save |

Not on/off settings, so they don't ask: how often you file, the turnover and e-invoicing answers, number prefixes. Closing
a business and deleting a login have their own longer steps.

**A new on/off setting** adds its words to `changeTexts.ts`, opens `ConfirmChange` from its button, and adds a line here
and a case to both tests.
