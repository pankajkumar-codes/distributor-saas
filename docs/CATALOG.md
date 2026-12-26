# Catalog: products and GST rate history

LLD-3 parts S3-a (products) and S3-b (customers). The code is in `app/src/app/modules/catalog/`, and the migrations are catalog's `202610271010_catalog_products.sql` `202610271020_catalog_trgm.sql` and `202610271030_catalog_customers.sql`, plus refdata's `202610271000_refdata_uqc_codes.sql`. The product CSV import (S3-c) comes next.

## Routes (all under `/api/v1/b/{id}`)

| Route | Permission | Notes |
|---|---|---|
| `GET /products` | `catalog.view` | `q` matches a name fragment, a code prefix or an exact barcode. `status` is `active` (default), `archived` or `all`. `filter` is `no_hsn` or `price_needed`. `on` is the date for the rate shown, default today. Paging with `limit` and `offset`. |
| `POST /products` | `catalog.edit` | Needs an `Idempotency-Key`. A taxable product needs `rate: {rate, valid_from}`; other categories can't have one. |
| `GET /products/{pid}` | `catalog.view` | The product, with `version`, `in_use` and its whole rate history. |
| `PATCH /products/{pid}` | `catalog.edit` | Needs `If-Match: <version>`. A stale version gets 409 `stale_record`. |
| `POST /products/{pid}/archive`, `/unarchive` | `catalog.edit` | No `If-Match`. Idempotent, and bumps `version`. |
| `DELETE /products/{pid}` | `catalog.edit` | Needs `If-Match`. A soft delete, allowed only while the product has never been on an invoice (409 `product_in_use`). |
| `POST /products/{pid}/rates` | `catalog.edit` | `{rate, valid_from}`, with an `Idempotency-Key`. 409 `rate_exists_on_date`. |
| `POST /products/{pid}/rates/{rid}/void` | `catalog.edit` | A reason is required. 409 `last_rate`. |
| `GET /units` | `catalog.view` | The UQC list for the unit picker. |
| `GET /api/v1/refdata/gst-rates?on=` | signed in (refdata, `me_uow`) | The rates on `gst.allowed_rates` on `on` (default today in India), ascending, as decimal strings, for the rate picker. Empty before GST began. It lists rates and never suggests one. |
| `GET /products/import-template` | `catalog.view` | The CSV header row (`products-template.csv`): code, name, hsn, unit, sale_rate, gst_rate, gst_rate_valid_from, barcode, tax_category, has_cess, mrp. The `mrp` column is optional: a file without it changes no product's MRP; with it, a blank cell clears the MRP. The web page links to the same bytes as a static file, `web/public/products-template.csv` (#425), so the download needs no sign-in or script; `test_template_file.py` keeps the two equal. |
| `POST /product-imports` | `catalog.edit` | `{file_name, size_bytes}` with an `Idempotency-Key`. 201 `{import_id, upload: {url, fields, expires_at}}`: a presigned POST for exactly `uploads/b/<business>/<import>`, at most `catalog.import.max_bytes`. |
| `POST /product-imports/{id}/complete` | `catalog.edit` | Checks the file is in the store, then 202 `{job_id}` for the parse job. 409 `upload_missing` before the upload lands; calling it again returns the same job. |
| `GET /product-imports/{id}` | `catalog.view` | Status, counts, error, and the preview rows (`rows=new|changed|unchanged|invalid|conflict`, `limit`, `offset`) with each row's values, diff, errors and outcome. |
| `POST /product-imports/{id}/confirm` | `catalog.edit` | `{apply_changes}`. 202 `{job_id}` for the apply job; the same confirm while queued returns the same job. 409 `import_not_ready`, `import_already_applied`. |
| `POST /product-imports/{id}/discard` | `catalog.edit` | Ends an unconfirmed run with nothing saved. 409 `import_not_discardable` once confirmed. |
| `GET /customers` | `catalog.view` | `q` matches a name fragment or a GSTIN prefix. `status` is `active` (default), `archived` or `all`. Paging with `limit` and `offset`. |
| `POST /customers` | `catalog.edit` | `{name, gstin?, billing: {line1?, line2?, city?, pin?, state_code?}, delivery_same_as_billing, delivery?, credit_days}`, with an `Idempotency-Key`. |
| `GET /customers/{cid}` | `catalog.view` | The customer, with `version`, `in_use` and `warnings`. |
| `PATCH /customers/{cid}` | `catalog.edit` | Needs `If-Match`. `billing` and `delivery` replace the whole address they name; the result is checked as a whole. |
| `POST /customers/{cid}/archive`, `/unarchive` | `catalog.edit` | As for products. |
| `DELETE /customers/{cid}` | `catalog.edit` | Needs `If-Match`. Soft delete while never on an invoice (409 `customer_in_use`). |

## Rules

- **Rates come from refdata, never from the app.**
  - A rate must be on `gst.allowed_rates` for its `valid_from`.
  - `valid_from` must be on or after `gst.regime_start_date` and at most `catalog.rate_valid_from_max_days_ahead` days ahead.
  - Nothing fills or suggests a rate or an HSN (GC-P3).
  - The list only catches typos such as 81. Rates are compared as `Decimal`, so `"18.00"` is 18.
- **History is insert-only.**
  - `product_rates`, `product_rate_voids` and `product_rate_confirmations` take INSERT only. Since D-194 (#832) nothing writes `product_rate_confirmations` any more and no screen shows it; the rows saved earlier are kept.
  - A rate ends where the next live rate starts, and that end is computed, never stored.
  - A wrong rate is voided, with a reason, and a correct one is added.
  - The last live rate of a taxable product can't be voided.
  - Voiding the earliest live rate leaves the dates before the next one with no rate, so a back-dated line gets `no_rate_on_date`. That fails closed: nothing guesses a rate.
- **Recent change.** A rate warns when it replaced an earlier one at most `catalog.rate_change_warning_days` (30, inclusive) days before the date it is read for.
- **No "confirmed with CA" mark** (D-194, #832). A rate is the seller's own choice: what they enter is what their invoices and returns use from its date. Rate history shows where each rate came from (`source`: typed in or a product file) and when it was added (`added_at`); who added it is in the audit history. Confirmations saved before D-194 stay in `product_rate_confirmations`, unshown.
- **HSN** is optional ("Missing HSN"). When given, it must match refdata `hsn.pattern` (4, 6 or 8 digits, provisional; the 8-digit cap is open in `OPEN_QUESTIONS.md`).
- **Unit** must be a code in `refdata.uqc_codes`. For each code, `code-official_description` equals the GSTR-1 template's UQC string; a test pins this against the template's master sheet.
- **Codes.** A product code is unique ignoring case among products that aren't deleted, archived ones included. A barcode is unique ignoring case among active products.
- **Tax category.** Only `taxable` products have rates. A product that is not on any invoice yet (`in_use` false) may move between taxable and the other categories on an edit (D-103): becoming taxable needs `rate` (`{rate, valid_from}`, checked as on create) in the same PATCH; leaving taxable voids each live rate with the reason "Product changed to <category>" (kept in the rate history, audited). `rate` is refused on any other edit. Once a product is on an invoice the move is refused (`tax_category_locked`): create a new product with the right category. The product import still refuses the move.
- **Customers.**
  - A GSTIN is normalised and checked by business's gstin.md code: a bad one is refused (`gstin_invalid`, with gstin.md's words), the business's own is refused (`gstin_is_own`), and digits 1-2 must be a state (`state_code_unknown`). "Format looks valid" is all it proves (GC-P6).
  - The GSTIN state is derived, never typed. The billing state defaults to it; a different one is kept with a `billing_state_differs` warning, because place of supply follows the GSTIN.
  - The same GSTIN on two customers is a `gstin_shared` warning, not a block (branches billed separately). `pan_shape` is a warning too.
  - The billing state is required. With `delivery_same_as_billing`, no delivery fields may be sent; otherwise the delivery state is required.
  - PIN must match refdata `address.pin_pattern`; credit days run from 0 to refdata `customer.credit_days_max` (both provisional, PO).
  - Audit rows hold field names only, never a name, address or GSTIN (LLD-3 §9).
- **Money and rates** are decimal strings in and out. A JSON number is refused.
- **MRP** (#398, D-104) is optional: a decimal string with up to 2 decimals, not negative (`mrp_invalid`), stored as `numeric(14, 2)`; `null` or `""` on a PATCH clears it. It is display only: taxable value and tax still come from the line's rate, never from MRP (tax-inclusive pricing is CA-5). An MRP change is an ordinary product edit: it bumps `version`, needs If-Match and is audited as `product.updated` with the field name.
- **Tenant isolation.**
  - Every table has forced row-level security, and every query also filters on the bound business explicitly.
  - The rate tables use composite `(id, business_id)` foreign keys, so a row can't point at another business's product. Foreign key checks don't see row-level security, so the policies alone wouldn't stop that.

## Product import (S3-c1: the core, LLD-3 §7)

`catalog/product_import.py` holds the import as plain functions over the file's bytes; `catalog/import_jobs.py` runs parse and apply as jobs (`catalog.import_parse`, `catalog.import_apply`, keyed by the run, so one of each per run). Made-up 5,000-row file, locally: parse about 9 s, apply about 39 s, inside the worker's 15-minute limit.

- `start` makes a run waiting for its upload. Its object key is `uploads/b/<business>/<run>` (`storage.key_for`, #58), never the user's file name. The file's size is checked against `catalog.import.max_bytes`.
- `parse` reads the file with imports' `read_table` (CSV or Excel), checks the header (no missing, repeated or unknown column), checks every row and classifies it against the saved products: `new`, `changed` (with a diff of saved and file values), `unchanged`, `invalid` (with each field's error) (also a move between taxable and not taxable) or `conflict` (a code or barcode repeated in the file, or a barcode another product has). Nothing is saved to products yet. A cell that would run as a spreadsheet formula makes its row invalid.
- The upload is pinned to its key, its Content-Type (`.csv` or `.xlsx` only) and at most the size declared at start; complete requires exactly that size. Within the POST's 5-minute window the same POST can be sent again and replaces the object, so the parse reads whatever is stored when the job runs, and the checksum and preview describe those bytes, never the client's claim. A failed apply (a refusal, or the last retry) rolls back and leaves the run `failed`, which can be discarded.
- A job runs as the user who queued it, so it checks that user's role again when it runs: someone who left or lost `catalog.edit` in the meantime ends the run `failed` (`not_allowed`) with nothing saved. A parse refuses bytes whose size differs from the declared size (`upload_size_mismatch`), which closes the 5-minute re-POST window for a different-sized file; a same-sized replacement is read as whatever is stored, with its checksum and preview describing those bytes. An import row's `outcome` and `errors` can each be written once (a database trigger). The S3 store's POST conditions (exact key, size range, Content-Type, 300 s) have a test that does not load boto3.
- The same file (by SHA-256) is imported once per business: once a run applies it, a later upload is discarded as `already_imported` and points at that run. A new upload of a file still waiting in preview supersedes the old preview.
- `apply` saves `new` rows, and `changed` rows only when the user asks. It never applies `invalid` or `conflict` rows. Rows whose product moved after the preview (its version changed, or its code was taken) are marked `stale` and left alone (AC3-22). A changed rate adds a rate row from its `valid_from`, so history is kept; imported rates start unconfirmed. Every save is audited, with `catalog.import_applied` for the run. A second confirm is refused, and a failure rolls back the whole apply.
- `catalog.import_runs` and `catalog.import_rows` are tenant-scoped with RLS. Rows are written once and only their outcome is set later. Deviations from LLD-3 §7.2 are listed in the migration's header.

## For other modules (`catalog.interface`)

- `product_for_line(tx, product_id, on)` and `products_for_lines(tx, ids, on)`: the product, the rate in force on `on`, and the recent-change flag. (It still carries an old `rate_confirmed` flag, stored on invoice lines, which no screen or check uses since D-194.) Sales uses these on invoice lines.
- `customer_snapshot(tx, customer_id)`: name, GSTIN, its state, billing and delivery addresses (delivery is the billing address when they're the same), credit days and status. Deny `not_found` for unknown, another business's or deleted.
- `mark_used(tx, product_ids, customer_id=None)`: called inside finalize. It sets `first_used_at` once and raises `product_deleted` or `customer_deleted` if one was deleted in the meantime.
- `setup_counts(tx, on)`: feeds Home's products tile and the first-customer step (`active_customers`).

## Not yet

- Deleting old runs and their uploads after `catalog.import.keep_days` (LLD-6 retention), and the web screens for the import.
- Customer retention after business closure (LLD-6 owns the rule; the table holds buyer business data).
- Home's `first_product` and `first_customer` steps still read "not done"; wiring them to `setup_counts` is Home's change.
- The HSN-digits-by-turnover warning (`hsn_min_digits`), which needs business refdata.
- Usage events (`setup.first_product`, `setup.first_customer`): there is no usage-event table yet.
- `GET /products`, `/customers` and `/stock` take `sort`: a column key, with `-` in front for descending (#796). The allowed keys are listed in the API schema; anything else is a 422. The database sorts the whole list before it is paged, empty values come last both ways, and equal values keep the list's usual order. The same parameter works on the drafts, documents, receivables and purchase-invoices lists.
- Lists use `limit` and `offset`, the platform's paging, rather than the cursor LLD-3 §6 mentions.
- The product list computes `current_rates` for the whole business before paging, which is fine at R1 sizes; revisit with the NF-6 load check (S7).
- A rate that has dropped off `gst.allowed_rates` by the date it is read for comes back unflagged; LLD-4 decides the flag (`OPEN_QUESTIONS.md`).

## Stock (R2-M3)

Stock is a ledger: `catalog.stock_movements`, one signed row per change, insert-only (the table refuses update and delete from every role). The balance is the sum of a product's rows and is never stored. A mistake is cancelled by a reversal row, never edited. Routes under `/api/v1/b/{business_id}`: `GET /stock` (list with `on_hand`, `no_stock`, `price_needed`; filters `only=no_stock|price_needed`), `GET /products/{id}/stock-movements`, `POST /products/{id}/stock-adjustments` (signed quantity, reason, date), `POST /stock-movements/{id}/reversals`, `GET /products/{id}/stock` (one product's line, with `has_opening`) and `POST /products/{id}/opening-stock` (#797: quantity above zero, date, optional cost per 1 qty; once per product each time stock is turned on, `opening_exists` 409 after that). The product page shows on hand, the Add stock form (opening stock once, then add or remove with a reason) and the history, with Undo on adjustments (D-179). Setting the selling price per 1 qty is the existing `PATCH /products/{id}` (`sale_rate`), which also clears `price_needed`. "No stock" is information only: nothing here, and no invoice later, is refused for it. See D-081.

**Stock is a setting (#800, D-180).** It is off for every business until an owner or admin turns it on in Settings > Stock (`PATCH /profile` with `stock_tracking`; the profile shows `stock_tracking` and `stock_since`). While it is off, no movement is written by sales or purchases, the hand-entry routes and the history return 409 `stock_off`, `on_hand` and the Products list's `in_stock` are null, and no screen shows stock. While it is on, only movements made since it was last turned on count towards a balance or show in the history, so turning it off and on again starts afresh from opening stock; earlier movements stay in the table, and Undo on one returns 409 `before_stock_on`. There is no separate Stock page any more: `/stock` redirects to Products, which has an In stock column (`sort=in_stock`) and a "Price needed" view (`filter=price_needed`) while stock is on.

Purchase review (R2-M2) calls `catalog.interface.receive_confirmed_purchase_line(uow, ConfirmedPurchaseLine, today=...)` at the confirm step: it creates the catalog item if the line is new, writes one stock-in movement (none while stock is off), and is safe to retry (same ids back, `already_received`).

