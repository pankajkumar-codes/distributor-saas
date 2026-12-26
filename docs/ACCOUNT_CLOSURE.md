# Your data, closing an account and erasure (issue #699)

Pankaj asked on 2026-12-14 for closing an account and erasing its data to be built in Settings, not handled by
email to support. The privacy policy and terms drafts (v3) promise three things "from Settings": download
everything, close the account, erase the data. This document tracks what is built.

| Part | What | Status |
|---|---|---|
| 1 | Download all your data (this PR) | Built, switched off (`account.data_export.enabled`) |
| 2 | Close account: exit survey, retention offer, read only with Undo, emails to the owner and support | Built, switched off (`account.closure.enabled`) |
| 3 | Reminder 7 days before, and erasure of everything at the end of the window | Built, switched off (`account.closure.enabled` and the `account-closures` schedule) |
| 4 | Delete my login for a team member | Built, switched off (same two switches as closing) |

## Part 1: Download all your data

Settings › Your data (`/b/:businessId/settings/data`), owner only (permission `business.export`).

- `POST /api/v1/b/{b}/data-exports` (Idempotency-Key) starts an export, or returns the one still being made, and
  writes the audit row `business.data_export`. `GET .../data-exports/latest` and `GET .../data-exports/{job_id}` say
  `none`, `preparing`, `ready` (a 60-second link), `expired` or `failed`.
- The job `account.data_export` runs as the owner who asked and re-checks the permission and the switch. It asks each
  module, through its interface, for its part (`<module>/data_export.py`):
  - every row of the module's own tables that row-level security shows this business, one CSV per table
    (`business/`, `catalog/`, `sales/`, `returns/`, `uploads/`), written with formula-safe cells, JSON columns as
    JSON text, logo and signature images left out;
  - `team/members.csv` (the Team tab's columns) and `team/audit-log.csv` (as the audit log's CSV export writes it);
  - `support/requests.csv` (every support request raised in Kartaa, one row per message; issue #812);
  - every issued document's PDF that is ready (`sales/pdf/`). A document with no ready PDF gets one asked for now
    through the Download PDF path, at most `account.data_export.max_new_pdfs` per export; README.txt and the screen
    say how many are still to come, and the next export includes them;
  - every GSTR-1 / IFF file and period workbook Kartaa made (`returns/files/`, `returns/period-files/`), and each
    purchase bill still stored (`uploads/purchase-bills/`). A file no longer stored is listed in README.txt.
- Not included: staged rows of marketplace reports (`imports.import_rows`, `import_runs`) and product-import runs,
  which are working copies of files the business uploaded; sessions, codes and other sign-in secrets.
- The ZIP is written to the storage area `data-exports`, which S3 expires after 7 days
  (`account.data_export.keep_days`; a tools test keeps the two equal).
- Code: `app/account/` composes the modules through their interfaces only (`.importlinter`), like `app.home`.

Size: the worker Lambda has 1,024 MB of memory and 512 MB of /tmp. The ZIP is spooled to /tmp past 16 MB and the job
fails with `too_large` past `account.data_export.max_bytes` (300 MB); the screen then asks the owner to write to
support. A business that reaches it needs the export split by financial year (LLD-6 §5.1). Raw marketplace report
files are not copied.

Demo: `./demo.sh --account` (or `.\demo.ps1 -Account`) turns the switch on in the demo database only.

## Part 2: closing

What Pankaj asked for on 2026-12-14: the user downloads everything first; before deletion we ask whether they really
want to go (email or call); a retention offer (for example one month of filing free, at most two free months in any
12 months); a short survey on why they are leaving. He decided the same day that erasure runs at the end of the
window without a team approval: the window is the team's time to email or call. Built flow
(Settings › Your data › Close this business, `/b/:businessId/settings/close`, owner only, `business.close`):

1. Download from the last 7 days (Part 1).
2. Exit survey (tick boxes and an optional comment; "Prefer not to say" is an answer).
3. Retention offer, unless the business had 2 in the last 12 months. While Kartaa is free for now (D-074), the free
   month is stored as a credit for when payments start.
4. Password again (step-up), type the business name, optional "Call me before you delete".
5. The business turns read-only for 30 days: other members and share links stop; the owner can sign in, download and
   Undo. support@kartaa.co.in gets the request with the survey answers so the team can email or call.
6. Emails to the owner at closing, 7 days before erasure and when erasure is done.
7. Day 30: erasure, except what Kartaa must keep (its own billing records, one-year security logs, D-155).

How it is built:
- `GET/POST/DELETE /api/v1/b/{b}/closure`, `POST .../closure/offer` (`app/account/closure.py`); the records are
  identity's (`identity.closure_requests`, `identity.retention_credits`, migration `202612141200`). The status moves
  only through `identity.auth_set_closing`, which checks the caller is an active owner.
- Closing needs: the switch, a sign-in within `auth.stepup_minutes` (else 409 `reauth_required` and the page asks to
  sign in again), a download finished within `account.closure.export_max_age_days`, at least one survey answer, the
  typed business name, a phone number if "call me" is ticked.
- While `closing`: `resolve_principal` lets only owners in (others get the 404 of an unknown business and the business
  leaves their list); every permission but `.view`, `business.export` and `business.close` answers 409
  `business_closing`. Due-date reminders already skip any business that is not active.
- Mails after commit: `closure_started` to the owner (erase date, link back), `closure_requested_support` to
  support@kartaa.co.in (owner email, phone, call me, reasons, comment flattened to one line, offer shown); on undo
  `closure_undone` and `closure_undone_support`. The audit row keeps reason codes and choices, never the comment or
  the phone number.
- The offer stores a `retention_credits` row (`free_filing_month`, `account.offer.months`); at most
  `account.offer.max_per_year` in the last 365 days. Nothing charges or discounts yet (D-074).

Not done here: background jobs queued before the closing still finish; the business is not marked closing on every
screen (writes explain it with `business_closing`).

## Part 3: the reminder and the erase

Pankaj, 2026-12-14 10:44 UTC (decision card): on day 30 **everything** is erased, invoices and filed returns
included; nothing is kept 72 months (this replaces LLD-6 §5's design). The owner is told three times to keep their
download: at closing, 7 days before, and in the emails' 72-month line.

The worker's daily task `account_closures` (EventBridge `account-closures`, 10:00 IST, `app.account.closure.run_daily`):

1. Reads open closures due for a reminder or the erase through `identity.auth_closures_due` (IDs and times only;
   the task's one read across businesses). Nothing at all while `account.closure.enabled` is false.
2. `account.closure.remind_days` (7) days before `erase_after`: one `closure_reminder` email to the owner who asked,
   claimed with `closure_requests.reminded_at` so a second run sends nothing.
3. Once `erase_after` has passed, in one transaction that holds the closing lock Undo also takes (so an Undo
   arriving meanwhile waits, then finds nothing to undo), after re-checking that the closing is still open and due:
   - every object of the business in S3 under each app area's `<area>/b/<business>/` (the worker role gets
     `s3:DeleteObject` there; render-input expires by itself in a day). The bucket is versioned: a deleted object's
     old version stays until its area's lifecycle rule removes it, at most 30 days (no `DeleteObjectVersion` right);
   - then `identity.erase_closed_business(b)`: every row of the business in 73 tables, children
     before parents, through the insert-only guards (a delete is let through only for `erasure_owner` and only for the
     business named in `erasure.business`, which the function sets after checking the closure is due);
   - a `business.erased` audit row (rows and files deleted, counts only) and emails `closure_erased` to the owner and
     `closure_erased_support` to support@, after commit.
   If S3 fails nothing in the database is touched and the next day's run tries again; a failure is logged by
   business ID only and the others go on.

Kept after the erase, none of it customer, invoice or return data: the `identity.businesses` row (status `closed`,
`closed_at`, the name cleared), the closure request (survey reasons and dates; the comment and phone cleared,
`erased_at` set), and the audit rows of the closing itself (`business.closing_started`, `closing_undone`,
`retention_offer_accepted`, `erased`). Logins stay: the owner and members can still sign in to any other business
(part 4 is "Delete my login"). Database backups (RDS automated backups) keep a copy until they age out.

Who can erase: `identity.erase_closed_business` is owned by the new NOLOGIN role `erasure_owner` and executable by
`app_rw`. It refuses (`P0002`, "not due for erasure") any business without an open, not undone, not erased request
whose `erase_after` has passed, or that is not `closing`, so even the API role can only erase what an owner asked to
erase 30 days earlier. `app_rw` has no DELETE on any of those tables. `app/tests/test_account_erasure_postgres.py`
fails when a new table with a `business_id` is not in the function's list.

To switch it on: refdata `account.closure.enabled` = "true" **and** `enabled = true` for `account-closures` in
`infra/modules/stack/main.tf`, in the same change. With only the switch on, closings would never be erased.

## Part 4: Delete my login

For a team member who is leaving (admin, billing, CA): Settings › Two-step sign-in › "Leaving the team?" ›
`/b/:id/settings/delete-login`, shown and served only while `account.data_export.enabled` and
`account.closure.enabled` are both on (404 otherwise). `POST /me/delete-login` with the person's own email typed in:

1. a sign-in within `auth.stepup_minutes` (409 `reauth_required`), and the typed email must match (422
   `email_mismatch`; case and spaces ignored);
2. `identity.auth_delete_my_login()` (owner `identity_auth`, bound to the caller's `app.user_sub` and `app.user_id`,
   no arguments) refuses support users and anyone who owns an `active` or `closing` business (409 `owns_business`:
   the page tells an owner to close the business first). Otherwise, in one transaction:
   - every non-owner membership is deactivated ("login deleted") and loses its copied email, name and sub;
   - every live session is revoked (reason `closure`);
   - the `identity.users` row stays, because invoices, audit rows and other records name it, but its email becomes
     `deleted-<id>@deleted.invalid`, the name is cleared, `cognito_sub` becomes `deleted:<id>`, two-step sign-in and
     reminder emails are off;
3. a user-level audit row `auth.login_deleted` (no email in it);
4. the Cognito user is deleted (`AdminDeleteUser`, added to the API role) before the commit, so if Cognito refuses,
   nothing above is kept and the person can try again;
5. after the commit, a `login_deleted` email to the old address; the page clears the tab and the sign-in page says
   the login is deleted.

The businesses keep everything their members made. An owner of a closed business (already erased, or closed by
part 3) may delete their login. Signing up again with the same email later makes a new, empty login. Tests:
`app/src/app/modules/identity/tests/test_delete_login_postgres.py`, `web/tests/unit/delete-login.test.tsx`.
