# Marketplace payouts (feature flag `payouts.enabled`)

Status: part 1 of the marketplace payout and TCS check, built behind a switch that is **off by default** (D-150,
#647; Flipkart D-151, #650; Amazon D-152, #678). Pankaj turns it on after testing. Kartaa reads Meesho's "Payments to
date" file, Flipkart's "Settled transactions" report and Amazon's Date Range Transaction report, and keeps every line;
there is no screen yet. The checks (unpaid orders, return claims, TCS against sales) and the Payouts page come in later parts.

Source: PM research 2026-12-06, feature #5; spec "Spec: marketplace payout and TCS check" (Claude Doc, 2026-12-07,
linked from #647); Pankaj sent seven real months of Meesho payment files on 2026-12-08.

## Why

A marketplace pays a seller in batches that mix orders, returns, fees, TCS and income-tax TDS. To find out whether every
order was paid, sellers match several reports by hand. Kartaa already reads the tax reports for GSTR-1; reading the
payout report too lets it show what was sold, what was kept and what was paid, and later flag what looks wrong.

## What it is not

- **Not sales and not profit.** A payout line is a record beside the GST data. It is never a sale, an invoice or
  revenue, and fees are never netted off sales (CLAUDE.md 11, BUSINESS_RULES section 7). Nothing in GST filing reads
  these tables.
- **No marketplace API.** Upload only, like the tax reports.
- **No guessed layout.** A file in any other layout is refused whole (`layout_changed`); nothing is read from it.

## The switch

- Refdata key `payouts.enabled` (boolean, product row), `false` in `refdata/values/payouts.yaml`.
- While it is off every `/payouts` route answers 404.
- Demo: `./demo.sh --payouts` (Windows `.\demo.ps1 -Payouts`) turns it on in the demo's own database only
  (`demo/enable-payouts.sql`). No deployed configuration can turn it on (`tests/tools/test_demo_payouts_switch.py`).

## Meesho "Payments to date": the layout read

Checked on seven real files (June to 9 December 2026), shapes and totals only; no row was copied into the repo.

| Part | What the reader requires |
|---|---|
| File | The zip Meesho gives (one `.xlsx` inside) or that `.xlsx` |
| Sheets | Exactly `Disclaimer`, `Order Payments`, `Ads Cost`, `Referral Payments`, `Compensation and Recovery`, in that order |
| Order Payments rows 1-3 | The group headings, the 43 column names and Meesho's row of column letters and formulas, exactly as in `payouts_meesho.GROUPS`, `COLUMNS`, `LETTERS` |
| Lines | From row 4. A sheet with only "No data is available for these dates." has no lines |

- **Columns are read by position**, which the three header rows pin down. Two columns are both named "Fixed Fee
  (Incl. GST)" (Meesho's AD under Revenue and AC under Deductions), so names alone cannot be used.
- **Amounts are text in the file** and become exact decimals. Final Settlement Amount is the sum of 18 parts, the
  letters in Meesho's own formula over that column (`PARTS`); a line where it is not, to the paisa, is held.
- **Kartaa's heads:** sale (B), return (C), TCS (Q), TDS (T), compensation (R), claims (Y), recovery (S), and fees =
  the other 11 parts together (commission, platform fees, shipping, return premium and the like, as Meesho signs them).
  Every part is also kept by its letter (`parts`), so each total traces back.
- **TCS on the real files is 0.50% of the taxable value on every line**, although the formula label says 1%; TDS is
  0.1%. Kartaa reads the amounts charged and never computes a rate here. What to show as an "expected" TCS figure is a
  CA question (OQ-PO-3).
- **A line is a sub-order paid in one transaction.** The same sub-order came back in a later month with another
  Transaction ID (an adjustment after a return or RTO), so the key is sub-order number plus Transaction ID. The same
  key twice in one file is held (`same_line_twice`), never merged.
- **Not read for money:** Ads Cost, Referral Payments and Compensation and Recovery were empty in every real file, so
  their layout is unverified. Their data rows are counted in the file's `other_counts`.
- **Not kept:** the product name. The file has no buyer names or addresses.
- Meesho's Disclaimer sheet says the amounts are estimates that can change once logistics costs are set; the month
  answer carries that note (`estimate_note`).

## Flipkart "Settled transactions": the layout read (#650)

Checked on the five real files Pankaj sent (July to November 2026; two months had no orders). `payouts_flipkart.py`.

- **File:** the `.xlsx` from Seller Hub's Payments page (a zip holding exactly one is also taken). 16 sheets, in order:
  Report Help, Summary of report, Orders, then 13 sheets of charges not tied to an order (MP Fee Rebate,
  Non_Order_SPF, Storage_Recall, Value Added Services, Support Services Services, Fines, Google Ads Services,
  Review Accelerator Services, Insight Subscription Services, Ads, TCS_Recovery, TDS, GST_Details).
- **Orders:** row 1 group headings, row 2 the 76 column names; lines start on row 3. Both rows must match exactly.
- **Bank Settlement Value** (D) is SUM(J:R) by Flipkart's own heading: Sale Amount, Total Offer Amount, My share,
  Customer Add-ons, Marketplace Fee, Taxes, Offer Adjustments, Protection Fund, Refund. Taxes (O) is kept as its three
  parts, TCS (AK), TDS (AL) and GST on MP Fees (AM), and must equal their sum. On all 52 real lines both held.
- **Named heads:** J sale_amount, R return_amount (Refund), AK tcs, AL tds, Q compensation (Protection Fund). Every
  other part (offers, add-ons, marketplace fee, GST on it, offer adjustments) is in `fees`, as Flipkart signs it.
- **Key:** Order item ID + NEFT ID. The Order ID is kept too (`order_id`). Flipkart writes `ZERO_PAYMENT_ADVICE` as
  the NEFT ID of a settlement that moved no money; it is a line like any other.
- **Skipped, not held:** rows with only Flipkart's leftover formula cells in the Buyer Sale Details columns.
- **"NA"** in the order details is read as no value. Item Return Status goes in `status`; Return Type in `reasons`.
- **Not read for money:** the 13 other sheets. In the real files only Ads (one row) and GST_Details had rows. Their
  data rows are counted in `other_counts`; they are charges such as ads and storage that are not on an order line.
- **Not kept:** Product Sub Category, Additional Information, invoice ids, shipping weights. The report has no buyer
  names or addresses.
- A file uploaded under the wrong marketplace is refused as `wrong_marketplace_meesho` or `wrong_marketplace_flipkart`
  when it reads cleanly as the other one, so the message says which to choose.

## Amazon Date Range "Transaction" report: the layout read (#678)

Checked on the five real monthly files Pankaj sent (July to November 2026, 65 rows). `payouts_amazon.py`.

- **File:** the CSV from Seller Central, Reports, Payments, Date Range Reports, report type **Transaction** (a zip
  holding exactly one CSV is also taken). The Summary report (a PDF of monthly totals) is not it and is refused as
  `file_type`; its totals were used to check the reader.
- **Layout:** 13 explanation lines above the table, each exactly as Amazon writes it, then the 29 column names. Any
  change is `layout_changed`; a CSV that is not this report is `not_amazon_transactions`.
- **Check:** `total` = the sum of the 13 amount columns from product sales to other, to the paisa, or the row is held.
  All 65 real rows held.
- **Heads:** product sales + shipping, gift wrap, promotional rebates + total sales tax liable is `sale_amount`, or
  `return_amount` on a Refund row (GST included, as the other marketplaces report it). TCS = CGST + SGST + IGST; TDS =
  Section 194-O. Selling, FBA and other transaction fees plus `other` are `fees`, except a SAFE-T Reimbursement's
  `other`, which is `claims`. The reader's July totals equal Amazon's July Summary PDF line by line (sales 535.00 with
  GST, refunds -336.00, fees -245.44, TCS -0.84, SAFE-T 28.99, transfers -70.02).
- **Transfers:** a Transfer row is money sent to the bank, not earned. It is kept with its amount as the part
  `transfer_to_bank`, and its settlement is 0, so the month's total is what was earned.
- **Dates:** posted times are UTC; the payment date is the posted day in India time. Amazon writes September "Sept".
  Transaction Status and Release Date are kept in `reasons` (deferred rows keep their release date).
- **Key:** Amazon gives a row no id. `sub_order` is the first 40 hex characters of a SHA-256 over the posted time,
  settlement id, type, order id, SKU, description and total, so a re-download gives the same keys; the settlement id
  is the transaction and the Amazon order id is `order_id`. The very same row twice in one file holds both.
- **Not kept:** buyer city, state and PIN code, and the product description of Order and Refund rows. Other rows keep
  their description (for example "Easy Ship weight handling fees").

## Holds

A held line is stored, shown in the month's `held` list with its reason, and in no total.

| Code | Meaning |
|---|---|
| `bad_amount` | an amount is not a number |
| `bad_date` | a date is not `YYYY-MM-DD` (with or without a time) |
| `no_sub_order` | no sub-order number in Meesho's shape (`digits_digits`); for Flipkart, no all-digit Order item ID or an Order ID not shaped `OD` + digits |
| `no_transaction` | no Transaction ID (Meesho) or NEFT ID (Flipkart) |
| `no_payment_date` | no payment date |
| `no_settlement` | no Final Settlement Amount |
| `parts_dont_add_up` | Final Settlement Amount is not the sum of its 18 parts (Meesho); Bank Settlement Value is not SUM(J:R), or Taxes is not TCS + TDS + GST on MP Fees (Flipkart) |
| `same_line_twice` | the same sub-order and transaction twice in one file |

## Records and idempotency (CLAUDE.md 10)

- `imports.payout_files`: one row per upload, `pending -> received -> read | rejected`, like GSTR-2B files. A file with
  the same checksum as one already read is turned away (`already_uploaded`). Every upload is kept.
- `imports.payout_lines`: every line as read, with its row on the sheet. Insert-only (trigger).
- **Overlapping files:** two downloads covering the same days are both kept. The month takes each (sub-order,
  transaction) from the latest read file that has it, so a line counts once and a later download's corrected amounts
  win; `replaced` says how many earlier lines were set aside.
- Both tables have row-level security by business; support access reads only.
- Audit rows carry ids and counts only, never a sub-order, transaction or amount.

## API (under `/api/v1/b/{business_id}`)

| Route | Who | What |
|---|---|---|
| `GET /payouts` | owner, admin, CA | months with lines, and the latest uploads |
| `POST /payouts/files` | owner, admin | start an upload (`marketplace: "meesho"` or `"flipkart"`, file name, size); a presigned POST |
| `POST /payouts/files/{id}/complete` | owner, admin | check the file arrived, queue the read |
| `GET /payouts/files/{id}` | owner, admin, CA | the upload and its status, counts or reason |
| `GET /payouts/{marketplace}/months/{YYYY-MM}` | owner, admin, CA | totals, every line counted (newest payment first), held lines |

The month is by payment date. Money is a 2-place decimal string.

## Next parts (spec slices)

- P2: the checks C1, C3, C5, C6 for Meesho and the Payouts page, from a mock first.
- P3: Flipkart's settled transactions report: **built** (#650), the checks for Flipkart still to come with P2's.
- P4: Amazon's Date Range Transaction report: **built** (#678).
- P5: the remaining checks and the Excel download.
