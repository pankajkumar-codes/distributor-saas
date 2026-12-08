# Marketplace payouts (feature flag `payouts.enabled`)

Status: part 1 of the marketplace payout and TCS check, built behind a switch that is **off by default** (D-150,
#647). Pankaj turns it on after testing. This part reads Meesho's "Payments to date" file and keeps every line; it has
no screen yet. The checks (unpaid orders, return claims, TCS against sales) and the Payouts page come in later parts.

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

## Holds

A held line is stored, shown in the month's `held` list with its reason, and in no total.

| Code | Meaning |
|---|---|
| `bad_amount` | an amount is not a number |
| `bad_date` | a date is not `YYYY-MM-DD` (with or without a time) |
| `no_sub_order` | no sub-order number in Meesho's shape (`digits_digits`) |
| `no_transaction` | no Transaction ID |
| `no_payment_date` | no payment date |
| `no_settlement` | no Final Settlement Amount |
| `parts_dont_add_up` | Final Settlement Amount is not the sum of its 18 parts |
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
| `POST /payouts/files` | owner, admin | start an upload (`marketplace: "meesho"`, file name, size); a presigned POST |
| `POST /payouts/files/{id}/complete` | owner, admin | check the file arrived, queue the read |
| `GET /payouts/files/{id}` | owner, admin, CA | the upload and its status, counts or reason |
| `GET /payouts/{marketplace}/months/{YYYY-MM}` | owner, admin, CA | totals, every line counted (newest payment first), held lines |

The month is by payment date. Money is a 2-place decimal string.

## Next parts (spec slices)

- P2: the checks C1, C3, C5, C6 for Meesho and the Payouts page, from a mock first.
- P3: Flipkart's settled transactions report (Pankaj sent five files on 2026-12-08).
- P4: Amazon, P5: the remaining checks and the Excel download.
