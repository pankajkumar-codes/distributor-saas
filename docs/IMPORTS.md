# Marketplace import parsing

Backlog: E4-1 (import engine), generic part. Code: `app/src/app/modules/imports/parsing`.

`parsing` turns an uploaded report into a **preview**: every source row with the raw
values of its mapped, non-personal columns, its normalized values when valid, its
errors, and a de-duplication key.
`app/src/app/modules/imports/staging.py` stores that preview as an import run (see "Storage" below). Neither
touches S3, stock or money. The upload/confirm API (in a business unit of work, LLD-0) and handing confirmed rows to commerce (T-202) are later slices.

## Flow

1. `read_table(bytes, filename, sheet=None)` reads `.csv` (UTF-8, BOM allowed) or
   `.xlsx` into a grid of strings and computes the SHA-256 of the bytes. A renamed copy
   has the same checksum, so the next slice can detect "already imported".
2. `parse(table, profile)` finds the header row, maps columns through the profile,
   validates and normalizes each row, and flags duplicates.
3. `ParseResult.summary()` gives counts per status for the preview screen.

## Mapping profiles

A `MappingProfile` (marketplace, report type, version) lists the fields we want, the
header spellings that may carry each one, its kind (`text`, `integer`, `decimal`,
`date`, `datetime`), whether it is required, the explicit date formats, and which
fields form the de-duplication key. Profiles are plain data (`MappingProfile.from_dict`)
so they can later be stored per business.

A profile is set `verified=True` only after it has been checked against a real report
(OPEN_QUESTIONS.md question 2), and confirm refuses a run from an unverified layout. Verified
today (D-125, D-126, D-128): the own-invoices Excel template, Amazon MTR B2C and B2B, Meesho tcs_sales
and tcs_sales_return, and Flipkart Sales and Cash Back. Own-invoice PDFs are verified from 28-Dec-2026 (#852, the owner's real November 2026 invoices). Every result carries `profile_verified` so the UI can warn on an unverified layout.

## Rules the parser enforces

| Situation | Result |
|---|---|
| Unsupported type, legacy `.xls`, non-UTF-8 CSV, corrupt workbook | Whole file rejected with a reason; nothing guessed |
| File over 20 MB, over 200,000 rows or 300 columns, xlsx inflating over 200 MB | Whole file rejected |
| Workbook with several sheets and none chosen | Rejected, listing the sheet names |
| Title/date lines above the header | Header searched in the first `header_search_rows` rows |
| Required column missing | Rejected, naming the missing fields |
| Two columns match one field | Rejected as ambiguous |
| Bad value in a row | That row is `invalid` with per-field errors; other rows unaffected |
| Amounts | `Decimal` only. Accepts `₹`/`Rs.`/`INR` prefix and Indian or western comma grouping. Rejects exponents, parentheses, `NaN`, odd grouping |
| Excel number cells | Converted to their shortest exact decimal text (`199.99`), never scientific notation |
| Dates | Only the profile's formats. A value that reads as two different dates under those formats is `ambiguous_date`, not guessed |
| Formula cells, or text starting with `=`, `@`, `+`, `-`, tab or CR (after folding look-alikes such as full-width `＝` and dropping invisible characters) | Row `invalid` (`formula`); formulas are never evaluated. Number fields still accept a leading sign |
| Digits from other scripts (e.g. `١٢٣`) in number fields | Row `invalid`; only ASCII digits are numbers |
| Blank rows | Skipped and counted |
| Same key, same values | Later copies `duplicate` |
| Same key, different values | All copies `conflict`, for review |

Amounts are compared canonically, so `10` and `10.00` are the same value for
de-duplication. Each valid row also carries a `content_hash` of its normalized values,
so a later re-import can tell "same row again" from "same external ID, changed".

## Storage (`imports` schema)

Migration: `app/src/app/modules/imports/migrations/202610261000_imports_staging.sql`.

- `import_runs`: one per uploaded file and report type: business, marketplace, report
  type, profile id and whether it is verified, filename, checksum, header row, summary
  (counts, and the names of the columns not stored), uploader's user id and time,
  status `staged` → `confirmed` or `discarded`. `app_rw` may update only `status`,
  `confirmed_by` and `confirmed_at`.
- `import_rows`: one per non-blank source row: row number, status, raw values of the
  mapped non-personal columns, normalized values (amounts as strings), errors, key
  digest, content hash, all `jsonb`. Insert-only: `app_rw` has no UPDATE or DELETE.
- **Personal and unmapped columns are never stored** (LLD-7 L7-2, AC7-12). A profile
  field marked `personal` (buyer name, address, phone, email) is matched so the header
  is found, then dropped from both raw and normalized values; columns the profile
  doesn't map, and cells beyond the header, are dropped too. Only their header names
  are kept, in the run summary, so the preview can say what was not stored. A key
  field can't be personal.
- Staging the same bytes again for the same business and report type returns the existing
  run, including when two uploads race (a partial unique index decides). A discarded
  run frees the file to be staged again.
- Each valid row is compared with the latest **confirmed** row carrying the same key for
  that business, marketplace and report type: `new`, `already_imported` (same values) or
  `changed` (for example a status moved from shipped to delivered). Staged but
  unconfirmed runs are not compared against.
- Row-level security (enabled and forced) keys off `app.tenant_id`, which the unit of
  work sets to the business id; with none set, `app_rw` sees and writes nothing, and a
  support session (`app.support_grant_id` set) gets no tenant access. Under a live grant
  (`platform.support_grant_active`), the `support_read` policy lets it read that
  business's runs and rows, never write them. `app_ro` reads only.
  Rows can only reference a run of the same business (composite key).

## Limitations

- `datetime` fields are kept as written, without a timezone. Whether a report's times
  are IST or UTC must be recorded per profile once samples arrive.
- Raw file storage and retention are handled when files are persisted (S8 `uploads`),
  not here.
- `.xlsx` files are read in openpyxl's read-only mode after `reset_dimensions()`, because
  some marketplace workbooks store no or a wrong sheet dimension and would otherwise
  read as the header row only.


## Uploads (R1-M3, `imports/uploads.py`, `api.py`, `jobs.py`, `readers/`)

A file is uploaded into a **section** (`amazon`, `flipkart`, `meesho`, `own_invoices_excel`, `own_invoices_pdf`).
`POST /uploads` checks the section, extension and size (refdata `imports.max_file_bytes`) and returns a presigned
POST for the exact key; `POST /uploads/{id}/complete` asks the store whether the file arrived at the declared size and
queues the `imports.parse` job (the upload is the job's natural key, so a second complete is the same job). The job
re-checks that the queuing user still has `uploads.create`, reads the object from this business's key, records the
SHA-256, and moves the upload to `parsed`, `stored` (a PDF, kept for later; nothing is read until R1-M6) or `rejected` with a reason and plain message. A read error, or an unexpected error on the last retry, settles the upload as `rejected` with `read_failed`, so the screen needs only the upload status. `imports.uploads` holds no
cell values; `raw_deleted_at` is set by the retention rule `purge_uploads` (see Retention below).

Roles: owner and admin upload; owner, admin and CA read (`uploads.view`); billing gets 404 (D-046).

**Readers** (`readers/`) are the plug-in point: `register(reader)` with an id, a section, a report type, `accepts`
(zip entry names), `detect` (required headers) and a `MappingProfile`. A reader is used in production only when
refdata `imports.profile.<id>.verified` is true. This slice ships no readers, so a platform file is rejected with
"We can't read this kind of report yet", and a PDF in the own-invoice section is stored (status `stored`) with no rows.

### Reading and staging (R1-M3 slice 2, `reading.py`, `runs.py`, `parsing/zipguard.py`)

For a section with readers the parse job (1) opens a `.zip` through the guard, which refuses a folder or odd name,
a password, a duplicate name, a file no reader of the section accepts (since D-218 a mixed zip is sorted instead, below), more than `imports.zip.max_entries` files,
or more than `imports.zip.max_inflate_bytes` once inflated (counted as it is read); (2) reads each file into a table;
(3) asks every reader of the section to `detect` it: none rejects with `unknown_layout`, more than one with
`needs_choice` (the choose endpoint comes with a second reader of one layout); (4) requires the reader's `gstin(table)`
to equal the business's own GSTIN (`gstin_missing`, `wrong_gstin`; the whole file is refused); (5) stages through
`staging.stage` with the reader's hold rule `classify`. Every file in the upload is read before any is staged, and
staging runs in the job's transaction, so a crash leaves no run and the retry starts again. A zip yields one run per
file; `uploads.run_id` points at the first.

A row that parsed as valid is `held` (with a `hold_reason` from `HOLD_REASONS`) or `skipped_zero` when the reader says
so. Held rows are kept and counted separately, never dropped or guessed, and are not counted as new, already imported
or changed. Their wording (`imports.held.<reason>.label`, `.effect_note`) and flags (`.accept_allowed`,
`.needs_ca_check`) are refdata, all provisional. `GET /runs/{id}` and `GET /runs/{id}/rows` (owner, admin, CA) return
the preview: counts, held-by-reason, a "layout unchecked" warning while the profile is not verified (by the reader and
by refdata), and each row's cells as read (non-personal mapped columns only), errors and plain reason.

### A file that waits, and a zip's PDFs (D-221, `reread.try_again`, `pdf_sort.py`)

`UploadOut.slow` is true once an upload has been `received` for five minutes. `POST /b/{id}/uploads/{upload_id}/try-again`
sends its job again, or makes a new one when that job ended without settling the file; 409 when nothing waits. One worker
claims a job, so asking twice reads the file once. When a job uses its five attempts, its `gave_up` handler refuses the file
(`gave_up`), so nothing stays "Reading". The retries themselves are in docs/RUNBOOK.md.

`bundles.process` gives `bundle.classify` a look inside each PDF (`pdf_sort.pdf_kind`): the own-invoice reading, then the
supplier-bill reading when the split is ambiguous, exactly as `reading.read_pdf`. `marketplace_order_invoice` is left out;
`bill_to_you` is staged as an upload already refused as a bill, with no parse job, so `to-purchases` works on it (its optional
`purpose` is any section). `bill_marketplace_fee` (D-226) is the same bill when every supplier in the PDF is on the fee
list (`purchases.is_marketplace_fee`): with no `purpose` it goes under Marketplace fees. A scan, a PDF of the seller's own that can't be split, and every PDF after 240 s stay
own invoices, and the reader says what they are.

### A page per place, and files left out (D-222, #949)

`/uploads` shows what to do next, a card per place and the zip option; `/uploads/amazon`, `/flipkart`, `/meesho` and
`/own-invoices` list every file of that place. A zip's files become ordinary uploads, also the ones left out: those are
stored as already rejected, with no job, under the page `bundle.place_of` names (their folder, their name, else own
invoices). `UploadOut.from_zip` names the zip and `GET /upload-bundles` lists the zips sent.

- **Duplicates:** `uploads.repeats` marks an upload `same_file` (equal bytes) or `same_invoices` (an earlier file holds
  every invoice in it) and names the earlier file. It offers nothing to add.
- **Non-GST:** `non_gst_invoice` (the PDF prints no GSTIN and no tax), `non_gst_named` (its folder or name says so) and
  `non_gst_by_seller` (`POST .../non-gst`, only where `can_mark_non_gst`, for a file that could not be read).
- **Many files:** the own-invoices page shows one line per file and asks the server about a file only when its line is
  opened; the checks behind "What to do next" run at most 6 at a time (`web/src/api/fewAtOnce.ts`).

### Looking at a file, and bills for Purchase invoices (D-223, #950, #951, `preview.py`)

`GET .../preview` on an upload, a purchase file, a confirmed purchase invoice or an own-invoice AI file answers `kind`
(`pdf`, `image`, `rows`, `other`, `gone`), the name, and a link to the stored file that works for 60 seconds. The file is
looked up by the caller's business, so another business gets 404; the support view has none of the four routes. `gone`
means the content was deleted. `rows` (a sheet or a zip) has no link: the screen shows the rows Kartaa read. A zip holding one
purchase bill answers with that bill (D-225, #956): reading the zip stores the bill as a file of its own and keeps its key,
name and checksum on the upload (`inner_key`, `inner_name`, `inner_sha256`); `UploadOut.inside` is its name. A zip read before
D-225 gets this when it is read again after the update.

The browser fetches the file from the link and pdf.js draws its pages on a canvas (`web/src/screens/preview/`). Nothing in
the PDF runs: no script sandbox, form or link layer is loaded. The site's security policy has no WebAssembly, so the
library uses its plain JavaScript decoders. Its worker, fonts and decoders are served from `/pdf-<version>/` on our own
site (`pdfFiles` in `web/vite.config.ts`).

A bill found among the uploads goes to Purchase invoices with `POST /uploads/{id}/to-purchases`, one by one or several at
once. `UploadOut.can_add_to_purchases` is true for a recognised bill, and for one of the seller's own photos or scans, which
the seller may say is a bill (reason `bill_by_seller`, audited, not read again). `UploadOut.purchase` says how the bill
stands there; the very same file already in Purchase invoices is found by its checksum
(for a zip, the checksum of the bill inside) and never added again. A read bill
whose supplier, number and year are already confirmed has `already_confirmed` in the list. A bill counts only once
confirmed.

### Scans and photos of own invoices, read by AI (D-227, #957, `own_ai.read_upload`)

An own invoice refused as `no_text_layer` or `photo` gets an `own_ai_files` row that points at the upload
(`source_upload_id`, migration `202612292100`) and the ordinary AI job. The upload keeps its row and its refusal until a
draft is confirmed; then the same upload is `parsed` with the run. `UploadOut.ai` says where it stands (`not_asked`,
`reading`, `not_read`, `to_check`, `confirmed`, `set_aside`), in words, with the drafts to open and what the invoice looks
like (`looks`, worked out from the GSTINs and tax read; never acted on). The photo card doesn't list these files again.

It is sent once by itself, up to `imports.own_invoices.ai_auto_reads_per_day` files a UTC day. `POST /uploads/ask-ai` sends
the ones that wait, and one whose reading failed (its empty draft is set aside, not erased). Every call is reserved before it
is made, against the caps of D-168 and D-169: `own_ai_files.ai_reads` counts them, and a counter of the day's reads holds the
month's cap while calls are in progress. No lock is held during a call. Marking the file non-GST or a bill sets its open
drafts aside; if AI is still reading, the answer is dropped.

### Reading again after an update, and mixed zips (D-218, `reread.py`, `contents.py`)

`imports.uploads.read_version` is a digest of the reader source files and the `imports.` reference data in force that day.
`UploadOut.read_again` is true while the stored content is still there, the version differs, and the upload was refused
(except for a wrong type or a changed file), parsed with no run, or has a staged run with no decided row. The page then sends
`POST /b/{id}/uploads/read-again` once: each due file is locked (`for update skip locked`), its staged runs are discarded, the
upload goes back to `received`, `imports.upload_read_again` is audited with the earlier result, and the usual parse job reads it
(natural key: upload and version). A confirmed run is never touched. If the new reading refuses a file that has a confirmed run,
the upload stays `parsed`.

A zip whose files are not all one report is sorted by `contents.sort`: sales files are staged as before, a marketplace's own
summary and an invoice list go to their own readers, and files that are not needed or not known are listed in
`imports.uploads.contents` and shown as `UploadOut.warnings`. The zip is refused only when nothing in it can be used. The
zip guard's limits (password, odd names, size, `imports.zip.max_entries` sales files) are unchanged.
`UploadOut.repeat_of` names the earlier upload when the same report was already read.

### Discard, sections and overlap (R1-M3 slice 3)

`POST /runs/{id}/discard` (owner, admin; audited as `imports.run_discarded`) sets a staged run aside and frees its file
to be uploaded again; repeating it is a no-op and a confirmed run answers 409 `run_not_staged`. `GET /upload-sections`
(owner, admin, CA) always returns the five sections with `status` exactly one of "not uploaded", "processing" (a file is
received or parsing), "rows held" (a live staged run has held rows) or "ready"; rejected, expired and discarded uploads
do not count as uploaded. The two own-invoice sections are `enabled: false` until their readers exist (R1-M5, R1-M6).
`UploadOut.run_ids` lists every run of an upload (a zip makes one per file; `run_id` is the first).

On the upload path a record that another live staged file of the same report type already holds is shown as a
`duplicate` (error code `duplicate_in_other_file`) so the preview never promises a count that confirming both files would
double; the first file keeps it and discarding that file frees it for files uploaded afterwards. Rows already staged as `duplicate` in a later file stay so (rows are insert-only): the user discards that file and uploads it again, and the page says so. The rule covers only rows that would be `new`; a `changed` row present in two live files is not flagged and is settled at confirm (StaleRun). The older flow (catalog, confirm) leaves this off and
settles overlap at confirm (StaleRun).

### Deciding held rows (R1-M3 slice 4, `runs.resolve`, `imports.row_resolutions`)

`POST /rows/{row_id}/resolve` (owner, admin; Idempotency-Key) takes `{action: "set_aside" | "accept", note}`. A decision
is a new insert-only `imports.row_resolutions` row (one per import row, held by a unique index so two simultaneous decisions cannot both land; the second is answered like a decided row; nothing is updated or deleted, and the
import row itself is never edited); it is audited as `imports.row_set_aside` or `imports.row_accepted` with the note as the
reason and no cell values. `set_aside` leaves the row out of the return and counts it as set aside; `accept` uses the row
as the file states it and exists only where refdata `imports.held.<reason>.accept_allowed` is true, shipped `false`
everywhere because whether an inconsistent row may be used is a PO and CA decision (CLAUDE.md rule 12). Only a held row
of a staged run can be decided (409 `run_not_staged` after discard or confirm; 422 `action_not_allowed`, `note_required`);
deciding the same way twice records nothing new, and a decided row cannot be switched. **For the slice that confirms a run (R1-M4/M5):** a row's own status stays `held` after a decision; confirm must read the row's resolution, must not import an unresolved or `set_aside` row, and may import an `accepted` row only as the file states it. `RowOut.allowed_actions` (label and
effect note from refdata `imports.action.<action>.*`) and `RowOut.resolution` carry the state, so the page needs no logic
of its own. `RunOut.counts.held` and `held_by_reason` count unresolved rows only, with `set_aside` and `accepted` counted
beside them; a section reads "rows held" until none remain, and `needs_ca_check` stays true for accepted rows whose reason
is flagged.

Not yet: `months` and `already_uploaded_of` on the run, the `from`/`to` filters and `GET /marketplace-coverage` (all need
the months a real reader reads from its file, R1-M4); value fixes (`enter_hsn`, `pick_state`, R1-M4).

## Amazon readers (R1-M4 slice 1, `readers/amazon.py`, `readers/base.py`)

Two readers, `amazon_mtr_b2c_v1` and `amazon_mtr_b2b_v1`, registered by `register_platform_readers()` at start-up.
A report is a CSV named `MTR_B2C-*.csv` or `MTR_B2B-*.csv`, alone or inside a zip (UTF-8 BOM allowed). A reader
claims a file by its header names, not by position or file name alone: six marker headers must be present and the
B2C reader refuses a file that has `Customer Bill To Gstid`. The business GSTIN is read from the `Seller Gstin`
column (compared in upper case); a blank or different one rejects the file whole (`wrong_gstin`).

- **Fields kept:** GSTIN, order/shipment ids, invoice and credit note numbers, the candidate dates (order, shipment,
  invoice, credit note), quantity, HSN, ship-to and ship-from state, taxable value, tax by head and rate, and for B2B
  the buyer GSTIN. Buyer names and addresses are never mapped, so never stored.
- **Rates** arrive as fractions (0.18) and are stored as percent through `FieldSpec.scale` (exact `Decimal`, never inferred).
- **Dedupe key:** `(seller GSTIN, shipment item id, transaction type, credit note no)`. An invoice number is *not*
  part of it: two units of one order share one, and a refund repeats its sale's. A blank credit note number is
  allowed in the key (`key_blank_ok`) because only refunds carry one.
- **Rows by type:** `Shipment` is a sale; `Refund` needs a credit note number; `Cancel` and `FreeReplacement` at zero
  value are `skipped_zero` (provisional, see OPEN_QUESTIONS); a Cancel carrying value is held `sanity`; any other type is held
  `unknown_txn_type`. Blank HSN, quantity or ship-to state hold the row (`blank_hsn`, `blank_qty`, `unknown_state`);
  IGST together with CGST/SGST on one row is held `sanity`.
- **Bill To against Ship To (#345, D-102):** on the B2B report only, the Bill To state is the first two characters of `Customer Bill To Gstid`; when it is in the state list and the Ship To state is not the same state (a name or a code; a state not in the list counts as different), the row is held `bill_ship_diff` and flagged for a CA check, never accepted as filed. The user releases it with `pick_state` and a note. B2C and the other platforms have no Bill To column and are read as before. See `docs/MARKETPLACE_POS.md`.
- **Guards against a wrong guess:** a rate above 100 or below 0 after scaling is held `sanity`, so a file that already
  writes `18` shows as held rows, not as 1800. A file naming more than one seller GSTIN is refused whole (`wrong_gstin`).
  `unknown_state` is held only for a blank state; an unrecognised state name is not yet checked against the state list.
- **To check on the first real report:** whether a real B2C file carries a `Customer Bill To Gstid` column (even empty),
  which would make the B2C reader refuse it and the B2B reader claim it; whether rates are fractions or percents.
- **Not mapped yet:** shipping, gift-wrap tax and TCS columns (exact header names unknown until a real file is checked).
- **Unchecked layout:** both profiles ship with refdata `imports.profile.<id>.verified` false, so every run shows
  the "layout unchecked" warning until a real report has been checked on the owner's machine.

## Flipkart readers (R1-M4 slice 2, `readers/flipkart.py`)

`flipkart_sales_v1` (sheet `Sales Report`, report type `orders`) and `flipkart_cashback_v1` (sheet `Cash Back Report`,
report type `cashback`) read one `Sales Report - <range>.xlsx`, alone or in a zip. A workbook with several sheets is
read sheet by sheet: each sheet a reader of the section names becomes its own table and run (the `Help` sheet is not
read; a sheet with a header and no rows makes an empty run with a "This report had no rows" warning, since a month may have no cash-back; a sheet with nothing at all is skipped). A reader declares its sheet
(`Reader.sheet`); a workbook none of whose sheets any reader names is read as before and refused if it has several.
The whole sheet is read whatever size it declares (the declared-size bug).

- **Rates** are kept as written (percent numbers like 18.0); a rate outside 0 to 100 holds the row `sanity`.
- **Sales rows** are held for: an event type or sub type outside Sale/Return and Sale/Cancellation/Return/Return
  Cancellation (`unknown_txn_type`), blank HSN, quantity or delivery state, IGST with CGST/SGST on one row, and a
  Cancellation carrying value (`sanity`), unless it is a Return / Cancellation row with negative amounts, which is its own
  credit note (#917). A zero-value one is `skipped_zero`. A Return Cancellation carrying value undoes an
  earlier Return, so with refdata `imports.flipkart_return_cancellation = net_against_return` (D-124, a judgement, provisional) it
  is read as the signed row the file states and nets against its Return in the return; `hold` brings back the `sanity` hold.
  The other checks (HSN, quantity, state, rate) still apply to it. Nothing marketplace is in a return before R1b, so this
  only decides what the preview shows.
- **Dedupe keys:** sales `(seller GSTIN, order item id, event type, event sub type)`; cash-back `(seller GSTIN, note
  id, order item id)`, a blank item id allowed.
- **Cash Back rows from 29 Dec 2026 (D-213)** are used: a credit note adds to its sale, a debit note takes off, with quantity 0 and the HSN of the order's Sales Report row. A row with an unknown type or state, the wrong sign, a cess or a registered buyer is held.
- **Cash Back rows before that** were all held as `cashback_adjustment` (new hold reason; the CA check is on). Cash back funded by the bank or Flipkart is not the seller's discount and the report does not say who funded it, so with refdata `imports.cashback_treatment = hold_until_seller_confirms` (D-124) the row offers `accept` worded "I paid for this cash back" (`imports.action.accept.cashback_adjustment.*`), with the usual required note; `hold_always` offers set aside only. The statement is kept and audited (`imports.row_accepted`). It does not make the Flipkart cash-back profile confirmable: `treatment_confirmed` stays false and whether a seller-funded bank offer meets s.15(3)(b)(i) is for a human CA. Migration
  `202611131400` widens the `hold_reason` check; no row changes.
- **The same all-sellers rule as Amazon:** a sheet naming more than one seller GSTIN is refused whole.
- **Personal columns** (customer name, address, pincodes) are not mapped, so never stored.
- **To check on the first real report:** the exact names of the tax rate and amount columns, the shipped-from and
  delivery state columns, and the Cash Back sheet's header names (the spec lists only some; its seller GSTIN column is assumed
  to be `Seller GSTIN`). Both profiles ship unverified.

## Months, coverage and filters (R1-M4 slice 4)

- **`summary.months` on a run** (`RunOut.months`, `["2026-07"]`): the months a marketplace's file name gives (#925), so an
  empty month counts as in and an order placed the month before doesn't stand for that month's report. Without a month in
  the name, or when no row's date falls in it, the calendar months of one date field each reader names (`coverage_field`:
  Amazon shipment date, Flipkart invoice date, Meesho order date for sales and return date for returns). It is **for the
  coverage view and the missing-report checks only**: it is not the return period.
  Which date places a row in a return is a CA question (spec section 5, item 1) and the build decides it (R1-M7). A sheet
  with no rows takes the months of the other sheets of its file. No migration: it lives in the run's `summary`.
- **`already_uploaded_of`** (`RunOut`): the id of an earlier preview of the same file that was discarded, so the page can
  say "you uploaded this before". A file that is still live is not a new run at all (the existing run is returned).
- **`GET /marketplace-coverage?from=&to=`**: months with any live preview, and for each of the three platforms the report
  types it needs (from its readers), the ones received, `complete` (all needed ones received) and `held_rows` (open held
  rows in those previews; a preview covering two months counts in both). Read-only; CA and members read it, another
  business gets nothing.
- **`from` / `to` on `GET /uploads` and `GET /upload-sections`**: an upload is listed when any month its live previews
  cover falls in the range (compared by calendar month). An upload with no month known (turned away, still being
  read, or no dated rows) is always listed in `/uploads`, since hiding it would hide a problem. `to` before `from` is 422.
- **`requirement_note`** on a section comes from refdata `imports.requirement.<section>.note` (wording to be settled).
## Meesho readers (R1-M4 slice 3, `readers/meesho.py`)

`meesho_sales_v1` (`tcs_sales.xlsx`, report type `orders`) and `meesho_returns_v1` (`tcs_sales_return.xlsx`, report
type `returns`) read the two workbooks of a month's zip (one sheet each, named after the supplier id). The return file
is the one with `cancel_return_date`; `transaction_type` is empty in the samples and is not used. The text `null` is a
blank (`FieldSpec.blank_tokens`, applied to the mapped fields of this profile). The supplier name and enrolment number are not mapped, so never stored.

- **Dedupe key and why (D-051).** Meesho's files carry no stable row id, and `sub_order_num` is not unique (a month had
  57 sales rows for 55 orders: the extra two were price adjustments). The key is the spec's composite
  `(gstin, sub_order_num, order_date, quantity, total_taxable_sale_value, total_invoice_value)` plus the file kind (the
  run's report type) plus an occurrence counter (`MappingProfile.occurrence_field`). Rows with the same key and the
  same content in one file are separate records counted 1, 2, ... in file order. Rows with the same key and
  different other values (state, rate, tax, shipping, HSN, dates) are never merged or dropped: **all of them are flagged
  `conflict`** (an ambiguous duplicate) for the user to look at. Cost: a re-issued file with a corrected taxable or invoice
  value looks like new rows, which the "changed" logic cannot see; the live-file overlap rule and the file checksum
  still stop the same file being staged twice.
- **Adjustments:** a row with quantity 0 and any value is held `price_adjustment` (a new reason, accept off, CA check on).
  A quantity-0 row with no value is `skipped_zero`. A blank quantity is `blank_qty`.
- **Other holds:** blank HSN, blank customer state (`unknown_state`), a rate outside 0 to 100, a negative taxable or
  invoice value on a row that has units, and a return with no `cancel_return_date` (`sanity`).
  `taxable + tax = invoice` is not checked: the values are long fractions and no tolerance is invented.
- **No tax split:** the file has one `tax_amount`; the build derives CGST/SGST/IGST from the place of supply (a CA item).
- **To check on the first real report:** the zip entry names (taken as exact from the spec), the date formats, and
  whether the sales file really lacks `cancel_return_date`. A sheet naming more than one seller GSTIN is refused whole.

## Value fixes and the local checker (R1-M4 slice 4b)

- **`enter_hsn` and `pick_state`** are new `resolve` actions with a `value`. `enter_hsn` is offered only on a `blank_hsn` row
  and takes an HSN in the shape refdata `hsn.pattern` allows (a typo check, never which HSN fits); `pick_state` only on an
  `unknown_state` or `bill_ship_diff` row and takes a code from the refdata state list. Both need a note, like every decision. They are stored in
  `row_resolutions` (`kind = 'fixed'`, `fix_field`, `fix_value`; migration `202611131500`, additive): insert-only, one
  decision per row, the same fix twice is one decision, a different value or another action is refused. **The row as the
  file said it is never changed**; the build (R1-M7) reads the decision to use the value. Runs count them as `counts.fixed`.
  The audit event `imports.row_fixed` names the field, never the value.
- **`enter_quantity`** (D-225, #955, migration `202612292020`) is offered on the seller's own invoices only, on a `blank_qty` or
  `pdf_unclear` row whose one unclear field is the quantity, and only when the reader's other hold rules pass with a quantity
  there (`runs.quantity_missing`). Such a row is labelled "Quantity missing". It takes a number above zero with up to 9 digits
  and 3 decimals, kept in `row_resolutions` like the other fixes, and `confirm` uses it for the document line.
- **`scripts/check_reader.py <file>`** (local only): prints which reader claims each file or sheet, which headers were found
  or missing, and row counts (new, held by reason, skipped, invalid by code). Never a cell value, GSTIN, order number, path or
  a sheet name a reader does not name. Writes nothing and uses no database or network. The reader `verified` flags stay false
  until someone has run it on a real report and the headers all matched; flipping a flag is then a reviewed refdata change.
- **Not built: the choose-reader endpoint.** No two real readers claim one layout, so `needs_choice` cannot happen (EM, 2026-11-13).

## Own sales invoices, Excel (R1-M5 slice 1, `readers/own_excel.py`)

The `own_invoices_excel` section reads our own template: one row per invoice line on a sheet named `Invoices`
(a CSV with the same headers is read too; other sheets, such as `How to fill`, are not read). `own_excel.COLUMNS` is
the one list of columns, so the template download (slice 2) and the reader cannot drift. The profile ships unverified
(`imports.profile.own_invoices_excel_v1.verified` false) until the owner has filled one real month and run the local
checker (`python scripts/check_reader.py --section own_invoices_excel file.xlsx`). The section is `enabled: true` since
slice 2, which adds the template download.

- **Template download (slice 2, `template.py`):** `GET /b/{b}/uploads/own-invoices-template` (`uploads.view`: owner, admin and
  CA; billing and strangers get 404) returns an .xlsx built in code from `own_excel.COLUMNS`: an `Invoices` sheet with the
  header row and no values (the Document type cell offers the three types), and a `How to fill` sheet the reader does not
  read. That sheet says in plain words that exports, SEZ supplies, reverse charge, advances, nil-rated or exempt supplies
  and e-commerce operator sales are not supported yet and must not be entered as ordinary rows. A test reads the generated
  workbook back through the reader, so the headers cannot drift. The blank template uploads as an empty run. The
  marketplace coverage view stays platform-only: an own-invoice run still carries its `months` (from the document date),
  so the `from`/`to` filters on uploads and sections apply to it; whether the build wants an own-invoice coverage row is
  R1-M7's to say.
- **Kept:** the seller GSTIN (every row; the whole file is refused unless it is the business's own, as for platform
  files), document type, number and date, the original invoice number and date of a note, the buyer GSTIN (the only
  buyer detail: the template has no name or address column and any extra column is not stored), place of supply, HSN,
  quantity, unit, taxable value, the rate as typed, the four tax amounts as typed, and the document total. Money is
  `Decimal` with the typed text kept. A rate of 0 is kept as typed.
- **Held:** `unknown_txn_type` (a document type other than Invoice, Credit note or Debit note),
  `missing_original` (a note with no original invoice number), `number_format` (a number that does
  not match refdata `imports.own_invoices.document_number_pattern`: the wording says to check it against the invoice,
  never that it is invalid), `blank_hsn` and `blank_qty` and `blank_uqc` (unit), `unknown_state` (place of supply blank
  or not a state name or code in refdata), `sanity` (a rate outside 0 to 100, IGST together with CGST or SGST, CGST
  different from SGST). The two new reasons are never acceptable as typed and carry the CA flag (D-053).
- **Not checked here (R1-M7 conditions):** taxable value times rate against the tax, intra- against inter-state from
  the place of supply, the HSN's minimum digits, and any period. Exports, SEZ supplies, reverse charge, advances,
  nil-rated or exempt marking and an e-commerce operator's GSTIN have no column and are not supported yet.
- **Identity:** seller GSTIN, document type, document number (each upper-cased with spaces removed for the key only)
  and the line's position within that document in the file. A later file with the same document and other values,
  with lines in another order, or with the same number reused in another financial year shows those rows as `changed`
  against a confirmed earlier file (or `duplicate` against a live one), never as a silent second copy.
- **Known limit (gate for R1-M7):** two different documents that carry the same number in one file are not caught by the
  reader. They are counted as lines 1 and 2 of one document (a test pins this), with no hold and no conflict, because
  a document's lines share a number by nature. The build must not assume the reader caught reused numbers: it has to
  check that the rows of one document agree on date, original invoice, buyer GSTIN and total (the template repeats the
  total on every line).

## Confirm check (R1-M7 slice 1, `confirm.py`)

`GET /b/{b}/runs/{run}/confirm-check` (`uploads.view`: owner, admin, CA; billing and other businesses 404; a run that is not staged 409 `run_not_staged`) says whether a staged run could be confirmed and, if not, why. It is read-only and decides nothing about tax. The confirm itself is slice 2.

Included rows are `new` and `changed` rows and held rows the user accepted or fixed; never a set-aside row, and never `already_imported`, `duplicate` or `skipped_zero` rows (counted in `left_out`). Each blocker has a code, refdata wording (`imports.confirm.<code>.label`), a count and up to 20 row numbers, never a cell value, GSTIN or document number:

| Code | When |
|---|---|
| `profile_not_verified` | the layout is not verified (LLD-7 L7-13). A local demo (`DEMO_READERS=1` in a debug environment, never on Lambda) opens this gate so synthetic files can be taken end to end; production profiles stay unverified. |
| `period_date_unconfirmed` | the profile has no `imports.profile.<id>.period_field` row. Flipkart and Meesho have one since M-4 was answered (D-127, issue #543); the Meesho two are provisional. |
| `rows_undecided`, `rows_invalid`, `rows_conflict` | a held row has no decision; a row could not be read; the file repeats a record with other values. Nothing is left out silently. |
| `document_rows_disagree` | lines of one document (own invoices: seller GSTIN, type, number, and the financial year of its date) differ on date, original invoice, buyer GSTIN or total. |
| `rows_conflict_across_runs` | a reader with a `cross_run_key` (Meesho: GSTIN, sub-order number, order date) has a live row of another file with the same key and different values. The user may set aside the new row (the only decision offered on a `new` or `changed` row, and only for such a clash); an older confirmed row stays. Reported even while the period date is open. |
| `hsn_too_short` | an included row's HSN (a fix replaces it) is shorter than `business.hsn_min_digits` for its date. With no turnover band the stricter count applies and the note `hsn_band_missing` says so (needs CA check). |

**Known performance limit.** Because `allowed_actions` on a `new` or `changed` row depends on the cross-file clash, every row-list or single-row request for a staged run of a reader with a `cross_run_key` (Meesho) loads every row of that run and the matching rows of other live runs to work out the clash. That is fine for a month of a small seller and slow for a very large file. The fix is a cap on rows per run or a query that fetches only the keys on the page; it can be a later slice.

The date used is the profile's `period_field` (a comma list, the first present wins), never the coverage `months` label (D-052). See D-056.

## Confirm into documents (R1-M7 slice 2, `confirm.py`, `documents.py`)

`POST /runs/{id}/confirm` turns a checked preview into confirmed documents and lines (insert-only tables, one document per seller GSTIN, kind, folded number and financial year of its date) and assigns each to a return once, by the filing period of the profile's period date. It runs the confirm check first and refuses with `confirm_blocked` while anything blocks. Other refusals: `changes_undecided` (a changed row nobody decided), `change_needs_correction_note` (an accepted change needs a note), `run_stale` (rows moved since the check), `period_locked` (409). Re-confirming the same run changes nothing.

Confirm locks the run row and the report type first, then re-runs every gate (`check`) inside the same transaction, so a file confirmed by someone else between a check and the confirm is seen, not missed. A row with no readable document date is an invalid row at staging and so blocks the confirm (`rows_invalid`); `rows_undated` guards the same case if a reader ever lets one through. A PDF row whose required field is unreadable also becomes an invalid row, which the check treats as undecidable: the seller corrects the source and uploads again.

Confirms are serialised per business (a second advisory lock beside the report-type lock). **Condition on a future PDF `treatment_confirmed` flag:** see OPEN_QUESTIONS; an Excel and a PDF run of the same invoice must not attach duplicate lines.

Only the own-invoice reader maps documents. A platform profile whose refdata `treatment_confirmed` is not true is refused with `treatment_unconfirmed` and its `open_ca_items`; the screen says the treatment is not settled yet, never that the data is wrong. `POST /uploads/none-this-month` and `GET` record that a section has nothing for a month (audited, counts only).

## Build a return from confirmed documents (R1-M7 slice 3, `filing/build.py`)

`imports.v_filing_lines` publishes the current line of every confirmed own-upload invoice and credit note (a superseded line is not shown); `filing.v_supply_lines` unions it with `sales.v_filing_lines` in view contract v1 (LLD-5 §3, columns unchanged, tested). `build_return(tx, instance)` is the one place that sums a return: a monthly GSTR-1 or an IFF uses the lines assigned to it; a QRMP quarter uses its own plus skipped IFFs forwarded to it for the liability tables, and its own plus every IFF month for Table 12, and its reconciliation adds the filed IFF months' liability. Each section row carries `source_refs` of the form `file name row N`. The result has a fingerprint over the instance, the debit-note count and every member line (stable in any order; one paisa or one line more changes it), `ca_flags`, `draft` (true until the return is locked) and `debit_notes`.

What is not in the build: debit notes (no supply class yet, so no section) and marketplace documents. `imports.v_unsummed_documents` lets the build count the debit notes dated in the instance's own period (a debit note has no return of its own, so an IFF month and the quarter that holds it both show it); the return shows them as "not in this return yet, needs CA check". **M8 must refuse, or warn with an explicit acknowledgement, on export while `debit_notes > 0`.** The units come from the file as typed (upper-cased; blank is `NA`, which is not on the list either); any unit not on the refdata UQC list, blank ones included, is named in a `uqc_unlisted` flag, and the mapping itself needs a CA check. Every build lists what it rests on and the CA has not answered (`ca_flags`: the builder's pending items, exports/SEZ/reverse charge/advances/nil-exempt, marketplace reports, UQC mapping), for the returns screen and the CA pack. S4 adds the checks and S5 the returns API.

## Checks over a build (R1-M7 slice 4, `filing/checks.py`)

`run_checks(tx, build)` returns the findings for a build, in registry order. **Report-only:** nothing blocks, changes a value or stops a build in M7; `level` (block, warn, info) is what the export in R1-M8 will act on. A finding has a code, a message that names the row (file and row number), `source_refs`, a `subject_fp` that moves when its rows move (for acceptances later) and `needs_ca_check`. It is read-only and gives the same findings twice for the same build.

LLD-5 §6 checks built: C-01 missing HSN, C-02 customer GSTIN (shape and check digit), C-03 document number length and characters (refdata `invoice.number.*`, provisional), C-04 same number twice in one financial year for one GSTIN and kind (case-insensitive), C-05 unknown place of supply, C-10 HSN digits below the minimum (`hsn_min_digits`; `needs_ca_check` while the turnover band is unset), C-12 a B2CS row netting negative (refdata `gstr1_offline.allow_negative_b2cs`, false until QA open item 3), C-16 relied-on refdata values not confirmed. Own-invoice and arithmetic findings (decision 6, no tolerance chosen, any difference shown): A-01 tax is not taxable x rate (difference shown), A-02 heads do not fit the place of supply, A-03 CGST differs from SGST, A-04 a number used in more than one financial year (information). C-13 (more rows than one file holds, warn; refdata `gstr1.offline_tool.max_lines`, provisional) and C-17 (the offline tool works tax out again per invoice-and-rate row: round half up of taxable x rate per head, CGST and SGST at half the rate, both figures shown, any difference, cess not compared; information within a paisa for each line in the row and a warning beyond it, D-220) are built in R1-M8 follow-up 1. C-07 (B2B rows but no HSN B2B summary), C-09 (the tables and the HSN summary do not reconcile, a QRMP quarter counting its IFF builds) and C-11 (an IFF's B2B taxable value over refdata `iff.max_taxable_value`, provisional, warn) are built in follow-up 2; C-07 and C-09 are blocks with the system-error wording, and the export gate keeps its own `reconciliation` reason beside C-09. C-06 stays an export gate reason (`not_open`), not a finding: as a finding it would show a block on every filed return (CEO, 2026-11-18). C-08, C-14 and C-15 are not built, with their reasons in OPEN_QUESTIONS. Some findings cannot arise from an upload because the file's row is held first (an over-long number, unequal CGST and SGST); the checks still run on them for sales documents and for a row a user accepted.

## The returns API over a build (R1-M7 slice 5, `filing/api.py`)

`GET /b/{b}/returns/{instance}` (`returns.prepare`: owner, admin and CA; billing and other businesses get 404, so does a GSTR-3B or PMT-06 instance, which is not built from supply lines) returns the on-screen GSTR-1 or IFF from the confirmed uploads: the instance, `draft` with a `banner` ("Draft: not filed..."), `report_only: true`, the fingerprint, line items and member count, totals (liability, Table 12, and the gap between them, which is zero when they agree), a summary per section (row count and totals), `debit_notes` (count and the "not in this return yet, needs CA check" notice), `ca_flags` (`kind` `portal`: what the file leaves out, for the seller to enter on the portal; `kind` `note`: how something is counted), `to_fill` (the sources whose lines have no unit, the marketplaces whose GSTIN is missing, and a unit to offer; #934), and the findings with `finding_groups` (code, level, count) so the screen can group a noisy code such as A-01 instead of listing it as errors. `GET .../sections/{section}?cursor=` lists one section's rows (`b2b, b2cl, b2cs, cdnr, cdnur, hsn_b2b, hsn_b2c`), 100 a page, each with `source_refs` (file and row). Amounts are exact decimal strings as stored; nothing is rounded. Both routes only read and the same data gives the same fingerprint. No acceptance, export or lock route exists yet (R1-M8).

## Own sales invoices, PDF (R1-M6 slice 1, `imports/pdf/`)

Wired into uploads in slice 2b (below). Slice 1 added the reader and its handoff. `InvoiceReader.read(pdf, limits)` returns `ReadResult(invoices, unreadable_pages)`; each
`ExtractedInvoice` has the Excel template's fields, its lines, the pages it came from and `unclear`, the document fields
not found or contradicting themselves. `to_table(...)` turns an extraction into a `SourceTable` with the template's
headers, one row per line (an invoice with no readable line gets one row with its document fields only), so staging,
hold rules and review are shared with the Excel reader.

`TextLayerReader` (`pdf_text_v1`) reads the text layer with pdfminer.six (MIT, pinned). It groups characters into
visual rows and cells, finds the line table by its headings (HSN, Taxable Value, GST %, CGST, SGST, IGST, Cess, Qty,
Unit), and takes the document number, date, original invoice number, place of supply, GSTINs and grand total from
printed labels. The seller's GSTIN is the one outside a Bill To / Buyer block; the buyer's is the one inside it (a
B2C invoice has none, and that is not "unclear"). A credit or debit note is told by its title. Amounts are parsed as
Decimal text, commas removed; dates become DD-MM-YYYY. No tax logic, no inference, no arithmetic check, and no buyer
name, address or item description is read into a result.

Several invoices in one PDF are split on the document number. A page naming a different number starts a document; a page
with no number, no title and no date continues the one before; anything else (two numbers on one page, an unnumbered
page that looks new) refuses the whole PDF with `ambiguous_split`. Refusals carry only a code: `not_a_pdf`,
`encrypted`, `unreadable`, `too_many_pages`, `too_complex`, `too_slow`, `too_many_documents`, `ambiguous_split`.
pdfminer follows no link, script or embedded file, and its debug logging, which prints raw tokens, is switched off. A
page with no text is listed in `unreadable_pages`; the time cap is checked between pages, so the page and character
caps are what bounds one page, with the 20 MB upload cap and the Lambda memory and timeout limits behind them (one
huge page can still use memory and time before a cap fires). The HSN shape is refdata `hsn.pattern`, passed to the reader; the
reader never decides a minimum length. Numeric dates are read day first (DD/MM/YYYY); one that is not a real date that way is
blank. The seller is the GSTIN outside a Bill To / Buyer block (the letterhead's), so a stray word like "from" cannot move one.

**Sandbox (S2a, `pdf/sandbox.py`, `pdf/worker.py`).** The parse never runs in the worker: pdfminer decodes a page's
streams before any cap of ours can look, so a small PDF can expand to hundreds of MB. `read_sandboxed(pdf, limits,
hsn_pattern, max_memory_bytes=...)` runs the reader in a child process that sets its own address-space and CPU limits,
has an empty environment apart from the code path, writes no files, and is killed when the wall clock runs out; any
failure comes back as a refusal code. Verified here on Linux with a synthetic bomb (a 400 KB PDF that expands to 400 MB:
refused in about 1 s under 512 MB, read in about 4 s under 1 GB, so the limit is what stops it). Not verified: the limit
inside a real Lambda (RLIMIT_AS counts address space, not resident memory, so the refdata value needs checking there before
the first deploy). Packaging, measured with `scripts/build_lambda.sh app` (aarch64 Python 3.12 wheels fetched by pip, nothing
run on arm64): the app zip is 36.1 MB zipped and 96 MB unzipped without pdfminer.six and 42.9 MB and 105 MB with it, against
Lambda's 50 MB limit for a zip uploaded directly (Terraform's `filename`) and 250 MB unzipped. Since #558 the build keeps only the botocore models of the services the app calls (`scripts/trim_botocore.py`), which brings app.zip to about 27.9 MB zipped, and fails the build over 40 MB. The memory value must be chosen against the
Lambda memory of the worker that calls the sandbox (the parent holds the PDF and the child's answer while the child may use
up to the limit), and checked on the first deployed arm64 build: address-space limits count mapped libraries, and a CI runner
passing the bomb test does not prove it. The child is not otherwise isolated: no network block, no syscall filter, no
process-count limit; with no credentials in its environment and no network code in pdfminer that is accepted for R1. Its
stdout is read in full before the 8 MB check, bounded by its own memory limit. The child's answer is itself untrusted: the parent
requires a JSON object, accepts a `refused` code only from the known set, and checks every field (a string of at most 100
characters or null, integer pages within the page cap, at most `max_documents` invoices and a bounded number of lines,
exactly the expected keys); anything else is `unreadable`. First-deployed-build checklist: (a) read a tiny PDF through
`read_sandboxed` in the deployed runtime as a smoke check, because the child's empty environment drops `LD_LIBRARY_PATH`,
which the Lambda Python runtime may need (pass it through if so; it is not a secret); (b) check the RLIMIT_AS value there;
(c) the child has no network block. The dependency audit in CI is
the EM's separate change; the Lambda size margin is about 7 MB zipped before an OCR layer.

Two more layouts are read since slice 4c (D-079). **Tax over "Rate" and "Amt":** when the row under the headings holds only Rate and Amt cells, each under a tax heading, the Amt cell becomes that tax's column and the Rate cell is kept out of the way; an IGST rate is the line's GST % only when there is no GST % column, and a CGST or SGST rate is never doubled into one (that stays blank and unclear). **Labels above values:** a row made only of known labels (invoice no, invoice date, date, place of supply, GSTIN, credit or debit note no) over a row with exactly one value cell under each is read as "label: value". If any label has no value under it, that label row is dropped and its fields stay blank and unclear. Scans and photos are the OCR reader's job (slice 4b, D-078, not used in production). Tested only on synthetic PDFs made in `tests/fixtures/pdf.py`; accuracy on real invoices is not known.

### Own-invoice PDFs in uploads (R1-M6 slice 2b, `readers/own_pdf.py`, `reading.read_pdf`)

**#853, files that are not sales.** `reading.not_a_sale`, before staging a PDF: a bill made out to the business (its GSTIN
in a buyer block, or printed after another business's letterhead GSTIN) is refused `bill_to_you`, or
`bill_marketplace_fee` when a marketplace on the fee list made it (D-226); an invoice that prints an
order number and "Sold by" (the per-order invoices Amazon, Flipkart and Meesho make) is refused
`marketplace_order_invoice`, since the sale is in the marketplace's report. "Original for recipient" is no longer read as a
buyer label. On a marketplace card, a file no reader takes is named by `side_files.recognise` (sheet and file names only):
`gstr1_summary`, `fee_report`, `order_invoices_list`, `invoice_pdfs_zip`. Each has a plain message in
`uploads.REJECT_MESSAGES`; `bad_zip` points to A zip of your reports. A PDF in a bundle goes through the same read, so none
of these is counted as a sale. **#903:** on the Meesho card, Meesho's invoice list (`Tax_invoice_details.xlsx`, sheet `Invoice_Info`, on its own or inside the TAX_INVOICE zip) is no longer turned away as `order_invoices_list` or `invoice_pdfs_zip`: `uploads.process` reads it with `doc_numbers` before any reader, keeps each row's kind, sub-order, number and order date in insert-only `imports.marketplace_doc_numbers` (RLS, audit `imports.doc_numbers_read` with counts only), and settles the upload as `parsed` with no run, so it is never a sale. A zip of reports sends that workbook to the Meesho card. Table 13 reads the published `imports.v_marketplace_doc_numbers` (docs/TABLE13_SPEC.md). A price-cut (CREDIT_DISCOUNT) note's PDF in the same zip is read in the PDF sandbox for its number and date only (`pdf/note_dates.py`, #907). **#910:** on the Amazon and Flipkart cards, the marketplace's own GSTR-1 summary is read by `summaries` into insert-only `imports.marketplace_summaries` (no run, never a sale; audit `imports.marketplace_summary_read`) and compared with the sales on the return by check C-25; `gstr1_summary` is now only for one uploaded on another card or in a zip with other files. **#934:** the unit Amazon states in that workbook (HSN Summary, UQC) is kept too, when the whole sheet states one, and used for Amazon lines that have none (D-219). **#911:** `stock_transfer_report` names a file whose header has a sending and a receiving GSTIN. See D-215. A PDF the strict own-invoice split refuses (`ambiguous_split`) is read once more as a supplier's bill (#851's rule: a page that only repeats the title continues it), only to name it: a bill to the business gets `bill_to_you`; nothing from that read is staged.

**#852 (December 2026), the owner's own invoice layout.** Read on 14 real November 2026 invoices (never committed; masked
layout in `tests/test_pdf_own_layout.py`):

- Headings stacked over two or three rows ("Taxable" over "Value") are joined into one heading row (`extract._stacked`).
- When the line table with a taxable value is an HSN summary, the item table above it (HSN and quantity, no taxable value)
  gives each HSN its quantity, only when the HSN codes in both tables match one to one; otherwise quantity stays unclear.
- "Total Payable" is a total label; "Taxable Rate" is the rate, not the taxable value.
- No unit column is not unclear: the line's unit is blank ("NA") and the build fills it from the seller's default unit for
  own invoices (Settings, Marketplaces you sell on, "Unit for your own invoices"), stored as `own_invoices` in
  `business.marketplace_settings`; until chosen, check C-18 blocks and says where to choose it.
- `pdf/derive.py`, after reading and before the table: a rate printed per half is doubled only when the CGST and SGST
  amounts prove it (each within a paisa of value x printed rate, and their sum not); an invoice that prints no place of
  supply and charges only CGST and SGST takes the seller's state (CGST and SGST are only charged within the state). An
  invoice with IGST keeps the place unclear and held.
- Refdata `period_field` doc_date, `treatment_confirmed` true and `verified` true from 2026-12-28; confirm treats a
  profile row that has not started yet as not set (`confirm._in_force`).

A PDF in the `own_invoices_pdf` section is no longer stored: the parse job reads it in the sandbox (limits from refdata
`imports.pdf.max_pages`, `max_chars_per_page`, `max_documents`, `max_seconds`, `max_memory_mb`; the HSN shape from
`hsn.pattern`), makes a table with the Excel template's headers plus `Unclear fields` (names of the fields not read,
never values) and stages it with `reading.stage_tables`, the same path as a spreadsheet: the seller's GSTIN check, hold
rules, preview, set aside, coverage months from the invoice date. The reader `own_invoices_pdf_v1` is the Excel reader's
profile with one hold first, `pdf_unclear`: a row with any unclear field is held, with the refdata wording, and is not
acceptable as read. A row missing a required field (document number, date, taxable value, rate) is an invalid row with
its errors, as in the Excel. Its report type is `invoices_pdf`, so the same document in an Excel and in a PDF are two
runs, not one that "changed". Refusals shown on the upload: `not_a_pdf`, `pdf_encrypted`, `pdf_ambiguous`,
`pdf_too_big`, `no_text_layer` ("This looks like a scan or a photo... type the rows or upload the Excel", also for a PDF
with one scanned page among text pages), `wrong_gstin`, `gstin_missing`, `read_failed`. The sandbox runs while the parse
job's transaction is open, for at most `max_seconds` plus a short grace. Limit: the value fixes (enter HSN, pick state)
are keyed to their own hold reasons, so a `pdf_unclear` row offers only "set aside" for now. Verified here on Linux,
PostgreSQL 16, Python 3.13, synthetic PDFs only; not in a Lambda.

## Excel versus PDF cross-check (R1-M6 slice 3, `crosscheck.py`)

`GET /b/{b}/own-invoices/crosscheck` (owner, admin, CA; billing and strangers get 404). Read-only, computed on request, no table: nothing is stored and nothing reaches a return. It lists every difference between the Excel and the PDF-read rows of the seller's own invoices; it never says which side is right.

- **Which rows.** Rows of live runs (staged or confirmed, never discarded) of report types `invoices` (Excel) and `invoices_pdf`. A row set aside is left out, as it will be from the return, so the difference it makes shows. An undecided held row (including `pdf_unclear`) makes its document `not_compared` (counted per side), never a false mismatch; an accepted or fixed held row counts, with a fixed place of supply applied. Invalid rows and rows with no document number or seller GSTIN cannot be placed on a document and are counted as `unplaced_rows`. A record several live files carry is counted once: `duplicate` and `already_imported` rows are skipped (they are the same record as a row of another file), and a later file's `changed` row replaces the older row with the same key, so a cumulative Excel (January, then January plus February) does not count January twice.
- **Per document**, matched on seller GSTIN, document type, document number (trimmed, case-folded) and the financial year of the document date, as the confirm check does. Compared: document date, buyer GSTIN, place of supply (a name and a code of the same state agree), the sum of taxable value, IGST, CGST, SGST/UTGST and cess, the invoice total, and the number of lines. An amount that is not a number is not read as zero: its document is `not_compared`. A blank amount column is zero. `live` comes from the runs, so an Excel with a header and no rows still counts as an upload for the note. Money is exact Decimal equality; no rounding tolerance is applied (a CA question, OPEN_QUESTIONS). A different line split with the same sums is not a difference.
- **Response.** `only_in_excel`, `only_in_pdf`, `mismatches` (per field: Excel value, PDF value; plus the row ids of both sides so the screen can colour the cells), `not_compared`, `matching`, per-side `live`, `documents`, `unplaced_rows`, and `compared` (an Excel and a PDF upload are both live). Cell values of buyer names and descriptions are not stored, so none can appear.
- **`show_validate_note`** is the R1 rule: true only with a live Excel upload and no live PDF upload. The web thread shows the note "upload invoices and we can validate" from this flag.
- **Too-complex PDFs.** A PDF that runs out of time or memory in the sandbox is now rejected as `pdf_too_complex` ("This PDF is too complex for us to read here. Type the rows or upload the Excel."), since it fails the same way every time; other unreadable files stay `read_failed`.
- **Size.** It loads every live own-invoice row of the business on each request: fine for the first customers. Add a month filter or a row cap before real history builds up (owner: R1-M6 follow-up, not yet done).
- **Not claimed.** Nothing here was run on a real invoice pair. A PDF with an unreadable required field stages invalid rows, which cannot be confirmed (R1-M7 confirm check), so it is listed as `unplaced_rows` here and the way forward is the Excel.

### Scans and photos: the OCR reader (R1-M6 slice 4b, D-078)

`pdf/ocr_reader.py` (`OcrReader`, id `pdf_ocr_v1`) reads a PDF that is only a picture. It rasterises with poppler's `pdftoppm` (longer side 2400 pixels) and reads each page with Tesseract (`--psm 6`, TSV), both run as separate programs with an empty environment (only `PATH`, one OCR thread, `LC_ALL`), a scratch directory, the remaining `imports.pdf.max_seconds` as the time limit and a bounded answer. Words become cells on rows in the same shape the text-layer reader builds, so the same field rules, hold rules, review screen and cross-check apply. A word that contains a digit and has Tesseract confidence below 60 is dropped, never kept as a guess, so the field stays blank and is named in `unclear`; a label word is kept down to 30. A page with no word it is sure of is `unreadable_pages`.

- **Not selected anywhere.** Nothing in `reading.read_pdf` or the worker uses it. In R1 a scan is held as `pdf_unclear` and the seller is asked for the Excel or a text PDF (CEO, 2026-11-18): Tesseract and poppler do not fit the Lambda package (about 7 MB of margin) and a container Lambda was not approved. It runs locally and in CI only.
- **Dependencies.** The programs `tesseract-ocr` (Apache-2.0) and `poppler-utils` (GPL-2, run as a separate program, not linked) are installed on the CI `app` job for the tests; no new Python package. Tests skip where they are absent.
- **Before any deployment.** poppler parses untrusted PDFs, so the rasterising must run inside a sandbox like the text reader's (D-055) and the container must be proved first. The Tesseract version is not pinned: CI installs the distribution's current package (5.5.0 on the run checked) and a developer machine may have another (5.3.4 here); both passed the tests.
- **Where the tests run.** The OCR tests need `pdftoppm` and `tesseract`. They run in the CI `app` job (which installs both, prints their versions and fails the tests if either is missing) and on a developer machine that has them; on any other machine they are skipped.
- **Cross-check coverage.** A test shows an OCR-read synthetic scan gives the same table rows (`to_table`) as its text-layer original, and the cross-check reads those staged rows. The cross-check itself (Postgres) was not run on an OCR-read upload.
- **Not claimed.** Tried only on synthetic pages drawn from our own fixture generator at 200 dpi. Nothing was run on a real scan, a phone photo, a skewed or low-resolution page, or a language other than English; accuracy on those is unknown. The confidence floors (60, 30) are first guesses, not tuned.

## Own sales invoices read by AI (#732, D-169, `own_ai.py`, `api_own_ai.py`, `readers/own_ai.py`)

For invoices the seller made outside Kartaa (Tally, a bill book, Excel) and has only as a photo, a scan or a PDF. Built
and **switched off**: refdata `imports.own_invoices.ai_reader_enabled` false. Same reader set-up as the purchase bill
reader (Claude Haiku 4.5 on Bedrock, India in-country profile, D-094, D-134), so it reads nothing until the steps under
"Before switching on" in the purchase section are done; the local demo's practice reader (`DEMO_READERS=1`) returns one
made-up sales invoice.

- **Upload.** `POST /b/{b}/own-ai-files` (refused with `ai_reader_off` while the switch is off), presigned POST,
  `.../complete` queues `imports.own_ai_parse`. JPG, PNG, PDF and HEIC are taken; HEIC is kept but not sent (Bedrock does
  not take it). A PDF is opened in the sandbox first only to refuse a bomb, an encrypted file or too many pages, and to
  count pages; its text is not used. The same file twice is `already_uploaded`.
- **Reading.** One call per file with a sales prompt (`bill_reader.PROMPTS["sale"]`: the seller is the business that
  issued it, the buyer its customer). The reply is checked field by field by `pdf/bedrock_reader._validate`; a field that
  does not fit is blank and named in `unclear`. One insert-only draft per invoice found (`imports.own_ai_drafts`, values
  as read, lines as a JSON array of text). Not read (switch off, HEIC, too many pages, a cap reached, a failure, nothing
  found): a PDF with a text layer gets one draft per invoice filled from the sandbox's text read, after `pdf/derive`, with
  reader `pdf_text_v1` and the business's own-invoice default unit on lines that print none (#867), so a value the PDF
  does not print (a quantity) is typed in and nothing else is retyped. Any other file gets one blank draft with
  `skip_reason` and a plain `skip_message`, to type in from the file. A `pdf_unclear` row held on the upload card points
  here (refdata `imports.held.pdf_unclear.effect_note` from 2026-12-28).
- **Spend caps** (Pankaj, 2026-12-14, decision card option A), reserved before the call and never given back, as #728:
  per business per month `imports.own_invoices.ai_reads_per_month` (300, separate from purchase bills, counted on
  `own_ai_files.ai_read_at`); per person per day and for the whole of Kartaa per day the purchase reader's own counters
  and caps (`imports.purchase.ai_reads_per_user_per_day` 100; `imports.purchase.ai_reads_platform_per_day` raised to 300
  from 2026-12-15, shared); a PDF over `imports.purchase.ai_max_pages` (5) is not sent.
- **Check** (`POST .../own-ai-drafts/{id}/check`, read-only, on the values the seller sends, never on the AI's). Blocks:
  the read seller GSTIN is not the business's own; no own GSTIN; document type; number missing or outside
  `imports.own_invoices.document_number_pattern`; date in the future; a credit or debit note with no original invoice;
  buyer GSTIN shape or check character (and not the seller's own); unknown place of supply; no line or over 300 lines;
  per line HSN shape and the minimum HSN digits for the seller's turnover on that date, unit, quantity, amounts that are
  not plain non-negative numbers, rate over 100, IGST with CGST or SGST, CGST and SGST apart by more than
  `imports.cgst_sgst_max_diff`; and a **duplicate**: the same kind, number (spaces and case folded) and financial year
  already in `imports.documents` (Excel, PDF, marketplace or an earlier AI invoice) or an invoice or note issued in Kartaa
  (`sales.v_filing_lines`, or `sales.v_cancelled_documents` for a cancelled one, whose `fy` column was added for this,
  #734; a practice document is in neither). Differences, shown with both amounts, that need the seller's tick
  `amounts_as_printed`: tax not equal to taxable value times rate (rounded half up to the paisa), tax heads against the
  place of supply (IGST expected between states, CGST and SGST within one), and lines not adding up to the invoice total.
  No tolerance is chosen (a CA question, as for A-01). `return_month` names the GSTR-1 month by the invoice date.
- **Confirm** (`POST .../confirm`, once per draft; `uploads.create`). Runs the check again, then writes the confirmed values
  as a one-invoice table in the Excel template's columns on sheet `AI`, inserts an `imports.uploads` row (section
  `own_invoices_pdf`, the AI file's key) and stages it with `OwnAiReader` (`own_invoices_ai_v1`, report type
  `invoices_ai`, verified because every row was checked by the seller), then runs `confirm.check` and `confirm.confirm` in
  the same transaction: hold rules, the period lock (`period_locked`), the return assignment and the documents are the
  Excel template's. Any refusal rolls back everything, review included. `own_ai_reviews` (insert-only) records the
  decision, run and upload. **Set aside** records the decision and writes nothing to a return.
- **Web.** Upload your reports shows "Photos and scans of your invoices (read by AI)" only while the switch is on, with a
  camera button and the invoices waiting to be checked; `/b/{b}/uploads/ai/{draftId}` is the check screen (checks run as
  the seller edits; Confirm is disabled while something blocks or a difference is not ticked).
- **Data rights.** The three tables are in the business's data download (`uploads/own-invoices-ai/` for the files) and
  in the closed-business erasure (`identity.erase_closed_business`, migration 202612151610).
- **Tests.** `test_own_ai_postgres.py` (22, PostgreSQL, fake reader: read, switch off, failure, HEIC, monthly and shared
  daily caps, long PDF, other seller's GSTIN, buyer GSTIN, arithmetic tick, heads, CGST/SGST, HSN digits, future date,
  duplicates in imports and in Kartaa-issued invoices, filed month, set aside, roles and other businesses, insert-only,
  same file twice), `test_bill_reader.py` (sales prompt), web `ownAi.test.tsx`. **Not run:** real Bedrock, a real
  invoice photo, the camera button on a phone; accuracy on real invoices is unknown.

## Purchase invoices: upload, reading and review (R2-M2, `purchases.py`, `api_purchases.py`, D-084)

A business uploads a supplier's invoice as a PDF, or as a photo of a paper bill (JPG, PNG or HEIC), checks what we read on a review screen, and confirms or discards it. **Nothing reaches the catalog or stock before the business confirms.** At confirm, each line is received through `catalog.interface.receive_confirmed_purchase_line` (R2-M3) in the same transaction: a new catalog item (code, UQC, tax category, and rate with its valid-from date are the business's, the name and HSN are the line's) or an existing product, and one stock-in movement per line, once (source = the review and its line). A taken code, or any refusal from the catalog, undoes the whole confirm. The unit cost passed is taxable value divided by quantity, only when it is exact to two places (nothing is rounded for the ledger). `GET /purchase-code-check?code=` tells the screen whether a code is free before it submits.

- **Flow.** `POST /purchase-files` (presigned POST, same store and limits as other uploads; Idempotency-Key required) then `POST /purchase-files/{id}/complete` queues the job `imports.purchase_parse`, which re-checks the queuing user's role. The screen polls the job, then lists `GET /purchase-drafts?file_id=`. `POST /purchase-drafts/{id}/confirm` records the business's checked values; `POST /purchase-drafts/{id}/discard` sets it aside. `GET /purchase-invoices` lists confirmed ones. Permissions are the existing `uploads.create` (owner, admin) and `uploads.view` (also the CA); another business's ids answer 404.
- **Reading.** A PDF with a text layer goes through the same sandboxed text reader as own-invoice PDFs (`pdf_text_v1`), one draft per invoice found. A photo, or a PDF with a page that has no text, is **kept and gets one blank draft** (`reader: "none"`, every document field named in `unclear`), because no picture reader is switched on (Bedrock is off, D-077; OCR is not selected in production, D-078). The business types the invoice in against the stored file. Unlike own-invoice PDFs, a scan is not refused: the file is the paper to check against. A file that is not what its name says, or is encrypted, too big or too complex, is rejected with a plain message. The same file (checksum) twice is rejected the second time (`already_uploaded`), so a retry creates nothing twice.
- **AI reading of photos and scans (#595, D-134, `bill_reader.py`).** Built and **switched off**. When refdata `imports.purchase.ai_reader_enabled` is true and the environment configured a reader (Lambda env `BILL_READER_PROFILE`, which nothing deployed sets yet), a JPG or PNG photo, or a PDF the text reader could not read (a scan), is sent to Claude on Amazon Bedrock through the India in-country inference profile (Mumbai and Hyderabad only, D-094; Pankaj's choice, 2026-12-07). The reply fills in a draft (`reader: "ai_bedrock_v1"`): supplier name (new additive column `purchase_drafts.supplier_name`, API `supplier_name`), supplier GSTIN, number, date, total, and each line's item as printed, HSN, quantity, unit, taxable value, GST rate and tax. The reply is untrusted and checked field by field exactly like the paid PDF reader; a field that does not fit is blank and named in `unclear`. The review screen says "Read by AI ... check every field"; nothing reaches the catalog or stock before the business confirms. The file is never rejected by this step: HEIC (Bedrock does not take it), a refusal, a failed call, an empty reading, or a business over `imports.purchase.ai_reads_per_month` (300, a spend cap), the uploader over `imports.purchase.ai_reads_per_user_per_day` (100, across all their businesses), Kartaa over `imports.purchase.ai_reads_platform_per_day` (100 for now; Pankaj can raise it) or a scanned PDF over `imports.purchase.ai_max_pages` (5) all give the blank draft as before (#728, D-168: every call counts, whatever it returned, and is reserved before the call: `purchase_files.ai_read_at` under a per-business lock, and daily `platform.rate_counters` rows reserved in a short committed transaction on a second connection), with one audit row `imports.purchase_ai_read_skipped` (file id, reader id, a fixed outcome code; no value). The call is made inside the parse job's transaction. The web app shrinks a photo over 3 MB to a JPEG at most 2,400 pixels a side before sending, and has a "Take a photo of the bill" button (`capture="environment"`). **Local demo:** `DEMO_READERS=1` registers a practice reader (`ai_practice_v1`) that ignores the picture and returns one made-up bill; the review screen says it is a practice reading. **Before switching on (needs the live AWS account):** read the India profile's id from the Bedrock console and allowlist it in `platform_common/regions.py` (today every geography profile is refused, so the reader cannot run); a `bedrock-runtime` VPC interface endpoint (about USD 8 to 10 a month) and `bedrock:InvokeModel` on that profile for the worker role; check the Converse size limits (3.75 MB per image, 4.5 MB per PDF, marked unverified in the code); try it on a few of Pankaj's real bills. **Cost estimate (not verified on a bill):** about 2,000 input and 1,000 output tokens a bill, about USD 0.008 (Rs 0.70) at Claude Haiku 4.5 list prices. **Tests:** `test_bill_reader.py` (fake Bedrock client) and `test_bill_reader_postgres.py` (fake reader in the purchase flow: on, off, failed, HEIC, monthly cap, another business). **Not run:** real Bedrock, a real photo, the camera button on a phone.
- **Real supplier bills (#851).** Checked on Pankaj's real November 2026 bills (not committed; masked layouts in `test_pdf_supplier_bills.py`). On the purchase path only (`read_sandboxed(..., supplier_bill=True)`): a page that only repeats the title continues the bill when any date on it is one the bill already has, and pages that still cannot be split give no invoice instead of the `pdf_ambiguous` rejection, so the bill goes to the AI reader or becomes a draft to type in. A text reading that misses the supplier GSTIN, number or date, or a line's item, quantity, taxable value or GST rate, is handed to the AI reader when it is on (counted against the same caps); the AI's reading wins, and any document field it leaves blank is taken from the text reading of the same bill (`purchases._merge`). Text reader fixes, shared with own invoices: a GSTIN's party is decided per cell by the party heading over its column ("Buyer's Order No." and "Customer Care" are not headings; "Billing/Shipping Address" are), a label beside other text ("Invoice No.", "Dated") is joined with the value right under it, "5-Nov-26" dates, order/acknowledgement/delivery dates are not the bill's date, an "Amount" column is the value before tax only when the line table has no tax column, headings we do not read keep their values from being taken for the next column, a line number printed against the item is dropped, Shipped and Billed quantities give the billed one, value-only rows under the table (sub-total, tax, round-off) are not lines, a "Total ... Rs/₹" row is the bill total, and the supplier's name is read from "for <supplier>" over "Authorised Signatory". Under an item table with no tax columns, a Tally HSN summary ("HSN/SAC | Taxable Value | CGST Rate Amount | SGST Rate Amount", or IGST) gives each line its HSN's rate (the IGST rate, or CGST plus SGST when the two printed rates are equal) and its tax (taxable value times the half-rate, to the paise), the tax kept only when that HSN's lines add up exactly to the printed taxable value and amounts; otherwise the amounts stay blank and amber. Why the AI did not fill a bill in is kept as a fixed code on `purchase_files.ai_outcome` (additive column) and shown on the check screen with the code: `switched_off`, `not_configured`, `file_kind_not_read`, `too_many_pages`, a cap, `nothing_read`, or `pdf_paid_reader_denied` (AWS AccessDenied: the model is not yet enabled for the account, which AWS does on the first call by a user who may subscribe in AWS Marketplace and, for Anthropic, after the use case details are sent; or IAM), `_model_refused`, `_throttled`, `_unavailable`, `_reply_unusable`, `_failed`; AWS's own error code is mapped, its message is never kept. The Bedrock client now waits up to 120 s for a reply with one retry (`platform_common.aws.bedrock_client`): Converse answers only once the whole reply is written, and with the shared 5 s read timeout every bill read timed out and was retried twice. **Not run:** real Bedrock (the photos still depend on it in production).
- **Product names (#429, D-108).** The text reader keeps each line's item description (a column headed Description, Item, Product, Particulars, Goods or "Name of goods"; headings with Code, No, Sr, Sl or Id are not it). A row whose every cell sits under that heading is the line above's description wrapped, and is joined onto it. Spaces are folded and anything over 100 characters is cut at the last whole word. It is stored on `purchase_draft_lines.description` and the review screen offers it as the **product name**, which the business checks and may change; the name confirmed is the one sent, so nothing reaches the catalog unseen. A PDF without such a column, a photo and a scan give no name (typed in). A missing description is never added to `unclear`. Own sales invoice tables (`to_table`) drop it, so R1 staging, holds and the cross-check are unchanged. A serial-number column (S.No, Sr, Sl, #) is now a column of its own, so its numbers never join the description. **Not claimed:** tried on synthetic PDFs only, not on real supplier bills.
- **From Products > Import.** The product import page links to Purchase invoices for a supplier's bill (PDF or photo); the CSV and Excel import is unchanged.
- **Two sections (#546, D-129).** Each file is uploaded under a section (`purpose`): `resale`, "Goods I'll sell", or `business_use`, "Setup and business use" (laptops, furniture, rent, professional fees). The screen lists each section's files, bills to check (`GET /purchase-drafts?purpose=`) and confirmed bills (`GET /purchase-invoices?purpose=`, with the tax total) in its own tab. The business may move a bill to the other section on the check screen: the confirm's `purpose` is what counts, and it is kept on the review and on each line. A **business-use** bill receives nothing: no product, no stock movement, and its lines may leave HSN (or SAC) and quantity blank; sending a product or a new item for one is refused (`business_use_has_no_product`). A **goods** bill is received as before. The database checks a line's shape against its purpose. A **Reverse charge** tick (`reverse_charge`) is kept on the review. Both appear in `imports.v_purchase_lines`, in the purchase register (`section`, `reverse_charge`) and in the monthly workbook (Section, Reverse charge columns).
- **Goods received on (#550).** The check screen takes an optional date the goods or services arrived (for goods in lots, the last lot), kept as `received_on` on the review. Blank, or the bill date itself, means on the bill date. It cannot be before the bill date (`received_on_before_bill`, also a database check) or in the future (`received_on_in_future`). Input tax credit is due only once the goods are received (s.16(2)(b)), so the GSTR-3B "4 From purchase bills" tab counts a bill in the month of `received_on`, or of its bill date when there is none. The purchase register (`received_on`) and the monthly workbook (Goods received on column) show it; the register still lists bills by bill date.
- **Supplier credit and debit notes (#551).** A confirmed bill has its own page (`GET /purchase-invoices/{review_id}`, linked from the Confirmed list) where the business adds a note the supplier sent against it (`POST /purchase-invoices/{review_id}/notes`, Idempotency-Key honoured): kind (credit or debit), number, date, taxable value and tax per head. Insert-only `imports.purchase_notes` with RLS and an audit row (ids and kind only); published as `imports.v_purchase_notes` with the bill's section and reverse-charge tick. Refused: a note dated before its bill (`note_date_before_bill`) or in the future, a blank number, negative amounts, a note with nothing on it (`note_empty`), a credit note larger than what is left on the bill for any head (`credit_note_too_large`; lines plus debit notes less credit notes, checked under the bill's file lock), and the same kind and number twice from one supplier in a financial year (`purchase_note_exists`). A note **never moves stock**: a credit note may be a price cut, and goods sent back are adjusted on the Stock page. The GSTR-3B "4 From purchase bills" tab counts notes in the month of their date, takes credit notes off the 4(A)(5) total and adds debit notes (3B FAQ Q6; GST CA expert answer section 5); a note is kept out for the same reasons as a bill. The month a note counts in is our judgement, not something the CA answer states: we follow the note's own date, as GSTR-2B does when a supplier reports a note. A human CA should confirm this before go-live. When credit notes outweigh the month's bills the copy button is off. The monthly workbook gets a "Supplier notes" sheet and the register a `supplier_notes` list, only in a period that has notes.
- **Matching to your products (D-129).** On a goods bill that is still open, a read line whose description is the name of exactly one active product (spaces folded, case ignored) comes with `match` (the product's id, code and name), and the check screen puts the line into that product and says so. The business can change it. A name two products share, or none has, is not matched, and nothing is guessed from HSN or code. Matching is never offered for business use.
- **Review rules (server-side).** The supplier GSTIN is checked for shape and check character only (never "registered"); the invoice number 1 to 40 printable characters; the date not in the future; 1 to `imports.purchase.max_lines` lines; HSN by `hsn.pattern`; quantity above zero; amounts exact `Decimal` text, never negative; a line has IGST, or CGST and SGST, not both. Tax amounts and rates are stored as the business confirmed them: nothing is recomputed, defaulted or "fixed", and no rate list is assumed. Each confirmed line keeps the id of the draft line it came from (none when typed in), and each draft keeps its file and pages.
- **Business type never blocks (CEO, 2026-11-18, D-095).** Upload, complete, confirm and discard work whether or not the business has chosen a type; the earlier 409 `business_type_required` is gone.
- **Insert-only.** `purchase_drafts`, `purchase_draft_lines`, `purchase_reviews` and `purchase_review_lines` refuse UPDATE, DELETE and TRUNCATE for every role. A draft is decided once (a second confirm or discard is 409). A confirmed purchase is unique per business, supplier GSTIN, financial year and number, case and spaces folded (409 `purchase_already_confirmed`); whether Rule 46(b) folding is right for supplier numbers needs a CA check, as for sales documents.
- **No values in logs or audit rows.** Audit rows carry ids, counts and the reader id only.
- **India only (D-094).** The paid picture reader is still off. When it is switched on, `BedrockReader` refuses (`pdf_paid_reader_region_refused`, no call made) any model that is not a plain model id or the ARN of a foundation model in ap-south-1 or ap-south-2; `us.`, `eu.`, `apac.` and `global.` profile ids and every inference-profile ARN (system or application, even in India) are refused until that profile is reviewed and allowlisted, and the client is built pinned to India (`platform_common.aws.bedrock_client`). `in.` profile ids stay refused until one is read from the AWS console and approved.
- **Tests.** `tests/test_purchases_postgres.py` (13, PostgreSQL, real sandbox, synthetic PDFs and made-up photo bytes): read, review, blank draft for a photo and for a scan, same file twice, complete twice, wrong file kinds, server-side validation, decide once, duplicate invoice, discard, insert-only triggers, tenant isolation, roles, audit has no values. **Not run:** a real phone photo or scan (nothing reads one yet), real Bedrock, a browser run of the web screens (unit tests only, with a fake API).
- **Storage.** Files use the `uploads` area of the object store, so the raw-file expiry rule of that area applies; the drafts and reviews stay.

### Review fixes after Staff review (r2-review-1)

- Amounts are ASCII digits with an optional point only (`^[0-9]+(\.[0-9]+)?$`); look-alike digits such as "²" are a 422 `amount_invalid`, never a 500.
- Two confirms of one supplier invoice from different files that pass the pre-check together meet the unique index inside a savepoint and answer 409 `purchase_already_confirmed`; nothing is received.
- Confirm and discard accept an optional `Idempotency-Key`: a retry with the same key and body returns the first answer (including `received`); the same key with another body is `idempotency_mismatch`. The web screen sends one key per attempt.
- `gst_rate` above `imports.purchase.max_gst_rate` (100, a sanity cap) is refused. The confirm response carries `warnings` (never blocking, nothing recomputed): `tax_differs_from_rate` when taxable value x rate and the IGST/CGST/SGST columns differ by more than `imports.purchase.tax_tolerance` (0.01), and `unit_differs_from_product` when a line received into an existing product has a unit other than the product's UQC.
- Note (S4): the file row stays locked (FOR UPDATE) while the sandboxed PDF read runs, so a second reader of the same file waits; accepted for now as reads are short and capped.

## Retention of uploads (R1-M3, TD-18)

`retention.purge_uploads()` (the third rule of the retention Lambda, after `purge_drafts`) does two things in the
database and neither touches S3: a `pending` upload older than refdata `imports.upload.pending_minutes` (60) becomes
`expired`, and an upload older than `imports.upload.keep_days` (730 from 2026-12-14, D-158; 90 before) gets `raw_deleted_at`, so the page stops offering the
raw file. The object itself is removed by the bucket's own lifecycle rule for the `uploads/` area (`upload_retention_days`
in `infra/modules/storage`, 730); the Lambda has no S3 rights. **The two numbers must move together.** 730 days keeps every file until at least 90 days after the annual return due date for its year (#704). Once a year's annual return is recorded in Kartaa, that year's files go earlier, 30 days after its due date and after two warning emails, by the worker's `annual_file_cleanup` task, which also sets `raw_deleted_at` (D-162, `docs/ANNUAL_RETURN.md` section 8). Rows, runs, rows' held
reasons and decisions stay; nothing is deleted. The rule ships off (`retention.purge_uploads.enabled` false, like the others;
a dry run still counts) and a missing period row means keep. The definer may read only `id, business_id, status, created_at,
raw_deleted_at` and change only `status, raw_deleted_at, updated_at` on `imports.uploads`; never a file name or checksum.


## Marketplace documents (D-127, issue #544, slice D1)

`imports/marketplace_documents.py` turns the included rows of a Meesho or Flipkart run into the same `Doc` objects
as own invoices (pure, no database). Meesho: the value is `total_taxable_sale_value` (shipping is already in it and
is never added); tax is CGST and SGST each half of `tax_amount` rounded half up when the customer is in the seller's
state, else IGST; a sale is dated by `manifest_date` (`order_date` as a fallback), a return by
`cancel_return_date`; the sub order number stands in as the document number. Flipkart: Sale is an invoice and Return
a credit note by Buyer Invoice ID and date; a Cancellation with value is a credit note and a Return Cancellation a
sale document; signed amounts on a credit note are made positive.

### Confirm wiring and set-aside (slice D2)

Confirm now calls these mappers for the Meesho readers and the Flipkart Sales reader (`maps_documents`), and writes the
result as documents with source `marketplace`, the marketplace name and the operator GSTIN the mapper found.
`imports.documents` gets one nullable column, `operator_gstin` (additive migration; nothing is backfilled and existing
rows stay null).

A held row whose reason has refdata `imports.held.<reason>.set_aside_at_confirm` true (Flipkart `cashback_adjustment`,
Meesho `price_adjustment`; both from 2026-11-28, `provisional`, pending a human CA) counts as decided for the confirm
gate and is left out of the return. It is set aside when the file is confirmed: the decision is recorded in the row
resolutions like the seller's own set-aside, with a note, and left out at full sale value. The seller's "I paid for this
cash back" (`accept`) is unchanged and still brings a cash back row in (D-124 amended, not removed). Before
2026-11-28 the old behaviour stands: such a row is an undecided row and blocks. From 2026-12-29 (D-213) such a row is taken in
instead (`accepted`, with a note), so a file uploaded earlier and added later counts its cash back and price cuts.

**Not done yet (later slices):** `treatment_confirmed` is still false for every platform profile, so confirm still
says `treatment_unconfirmed` for them (these paths are exercised in tests by switching the gate on in code). The Flipkart
cash back reader has no mapper, so a cash back row the seller brings in is not turned into a document yet. The return
build has no B2CS Type E, no E-Commerce GSTIN on B2B and no marketplace netting (slice D3). Flipkart's file has no
operator GSTIN, which still has to be sourced. The period field rows and the two Meesho warnings are slice C (#543).

### Marketplace sales in the return (slice D3)

A confirmed Meesho or Flipkart document is now a supply line (source kind `marketplace_row`, with the marketplace and the
operator GSTIN), through the same two views as own documents (additive: columns appended to `imports.v_filing_lines`,
`filing.v_supply_lines` keeps its v1 columns). In the return:

- Table 7 keeps a marketplace's sales apart from the seller's own and writes them as type E, one row per place of supply,
  rate and operator, with `etin` in the file. A marketplace return is netted into the row of its own operator. Own sales
  stay type OE. The `typ` and `etin` names are our recollection of the GSTN format and have not been checked against a file
  the portal accepted.
- Check C-21 (block) names a marketplace row that has no operator GSTIN. Meesho's file has one; Flipkart's does not, so
  Flipkart sales stay blocked from the file until the GSTIN is sourced (open, nothing is guessed).
- The seller's own number rule (C-03) is not applied to a marketplace sale in Table 7, and a marketplace number is never
  suggested as an own series in Table 13 (own series by default, D-127).
- Any other marketplace row (one that would be B2B, B2CL or a note row) is refused by the builder as not built yet.

**Not done yet:** `treatment_confirmed` is still false, so none of this runs for a real file. Check C-18 still blocks every
marketplace line, because neither file has a unit and the portal's unit list needs one (a default unit is a CA/CEO
choice, open). Marketplace B2B with the E-Commerce GSTIN (`gstr1.marketplace_b2b_fill_etin`) and CDNUR for marketplace B2CL
returns are not built: no mapper produces a buyer GSTIN or links a return to its original invoice yet. Table 14 (tax collected by e-commerce operators, the M-1 TCS tab) is still not in the file: the seller enters it on the portal.
The M7 omission text on the return still says marketplace reports are left out until slice E.


### Flipkart's GSTIN setting (slice F1)

Flipkart's and Amazon's reports have no e-commerce operator GSTIN, so the seller enters "Flipkart's GSTIN for your
state" and "Amazon's GSTIN for your state" once each (#626), in Settings, Marketplaces you sell on
(`PUT /marketplace-settings/flipkart-gstin` and `/amazon-gstin`, owner or admin; `GET /marketplace-settings`
for anyone who can open settings). The server checks the format, the check character and the state code (refused when
wrong). A GSTIN of another state than the seller's, or one whose 14th character is not "C", is a warning and still saves.
It lives in `business.marketplace_settings`, insert-only, one new row per change, audited as
`business.marketplace_operator_gstin_set`. It is applied when a return is built (`filing/build.py::_lines`), not stored
on confirmed documents, so entering or correcting it needs no new upload. Check C-21 stays blocking until it is set; its
message and the return page link to the setting. Help text follows `ca-eco-gstin-where-to-find-v1.md`.

Not done yet: the default unit (F2, C-18 still blocks every marketplace line), and the refdata treatment flags stay false
until slice E.

### Unit for marketplace sales (slice F2)

Neither marketplace's report has a unit, and C-18 blocks a line whose unit is not on the portal's list. The seller chooses one
unit per marketplace (Amazon, Flipkart, Meesho) in Settings, Marketplaces you sell on, from the portal's list
(`GET /units`); none is preselected. `PUT /marketplace-settings/default-unit/{marketplace}` (owner or admin) refuses a code not on
the list and saves a new version only when the value changes (`business.marketplace_settings`, setting `default_unit`; audited
as `business.marketplace_default_unit_set`). It is applied when a return is built (`filing/build.py::_lines`), to marketplace
lines that have no unit; a unit a line already has is never replaced. C-18 asks for it on the return page too, once for every source that
has none. Until the seller chooses one for Amazon, the unit in Amazon's own Ready-to-File workbook is used when it states just one (D-219). The same workbook settles Amazon's B2B report for its month when its B2B and B2B CN sheets are both there and both without a row (D-220).

Not done yet: using the matched product's own unit (by SKU or name) before the default. Only Flipkart's file has a SKU, and
the documents do not keep it, so this needs the row's SKU carried to the build; it is the next slice (F2b). Until then the
default is the only source. Treatment flags stay false until slice E.


### Marketplace treatment switched on (slice E)

From 2026-11-29 the refdata flag `treatment_confirmed` is true for `flipkart_sales_v1`, `flipkart_cashback_v1`, `meesho_sales_v1`
and `meesho_returns_v1` (the old false rows are closed, new rows added; no value was changed). Amazon's profiles are not
changed and still say `treatment_unconfirmed`. `open_ca_items` no longer lists M-1, M-2, M-6, M-7, M-8, M-9 or V-2; what is left
is M-3 and H-8 (Flipkart cash back) and M-5 (Meesho price adjustments), which run on their safe defaults (set aside at confirm,
left out of the return at full sale value) pending a human CA. Flipkart sales has no open item, which a row says as `none`.
The marketplace line in the return's CA flags (`marketplace_reports`) now says what is true: Flipkart and Meesho sales are in on
an AI reading of the law, cash back and price adjustments are out, Amazon is not in yet. The treatment rests on the GST CA
expert's reading (D-127), not a human CA's.

Still not built: Table 14 (tax collected at source), marketplace B2B with the e-commerce GSTIN (`gstr1.marketplace_b2b_fill_etin`
is not in refdata), CDNUR for returns of marketplace B2CL sales, and the matched product's unit (F2b). Rows the portal's file
types (`typ` E, `etin`) are not verified against a portal-accepted file. Check C-18 and C-21 stay blocking until the seller has
set the unit and Flipkart's GSTIN.

### The matched product's unit (slice F2b)

A marketplace line has no unit in the file, and F2 filled it from the seller's default for the marketplace. F2b looks
for something better first: Flipkart's sales report has a SKU, and when it equals the code of an active product of the
business (spaces trimmed, case ignored, nothing fuzzy), the line takes that product's unit. A line with no SKU or no
matching product still takes the default; a unit the line already has is never replaced.

- **Meesho** has no SKU and no product name in its files, so its lines never match and always take the default. A name
  match is not possible until a name column is mapped, which has not been checked against a real Meesho file.
- Read at return-build time, like the GSTIN and the default unit. Nothing is stored on a confirmed document, so adding a
  product (or fixing its unit) changes the next build with no new upload.
- `imports.v_filing_lines` gets one appended column, `sku` (the row's SKU for marketplace documents, null otherwise),
  in an additive migration. `filing.v_supply_lines` and its v1 contract are unchanged: `imports.units_for_lines` reads the
  imports view and asks the catalog through its interface, and filing asks imports.
- The unit is the product's as saved; C-18 still blocks a unit that is not on the portal's list.
