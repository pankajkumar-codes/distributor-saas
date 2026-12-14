# Your data, closing an account and erasure (issue #699)

Pankaj asked on 2026-12-14 for closing an account and erasing its data to be built in Settings, not handled by
email to support. The privacy policy and terms drafts (v3) promise three things "from Settings": download
everything, close the account, erase the data. This document tracks what is built.

| Part | What | Status |
|---|---|---|
| 1 | Download all your data (this PR) | Built, switched off (`account.data_export.enabled`) |
| 2 | Close account: exit survey, retention offer, 30 days read-only with Undo, emails, erasure | Design waiting on Pankaj's choices |
| 3 | Delete my login for a team member | Not started |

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

Limits, to revisit with real data: the ZIP is built in the worker's memory in one job (fine for a small business; a
very large one may need parts by financial year, as LLD-6 §5.1 proposed); raw marketplace report files are not
copied.

Demo: `./demo.sh --account` (or `.\demo.ps1 -Account`) turns the switch on in the demo database only.

## Part 2: closing (to confirm with Pankaj before building)

What Pankaj asked for on 2026-12-14: the user downloads everything first; before deletion we ask whether they really
want to go (email or call); a retention offer (for example one month of filing free, at most two free months in any
12 months); a short survey on why they are leaving. Proposed flow:

1. Download from the last 7 days (Part 1).
2. Exit survey (tick boxes and an optional comment; "Prefer not to say" is an answer).
3. Retention offer, unless the business had 2 in the last 12 months. While Kartaa is free for now (D-074), the free
   month is stored as a credit for when payments start.
4. Password again (step-up), type the business name, optional "Call me before you delete".
5. The business turns read-only for 30 days: other members and share links stop; the owner can sign in, download and
   Undo. support@kartaa.co.in gets the request with the survey answers so the team can email or call.
6. Emails to the owner at closing, 7 days before erasure and when erasure is done.
7. Day 30: erasure, except what Kartaa must keep (its own billing records, one-year security logs, D-155).

Open for Pankaj: whether invoices and filed returns are erased on day 30 or kept 72 months (LLD-6's design), and
whether erasure waits for a team approval.
