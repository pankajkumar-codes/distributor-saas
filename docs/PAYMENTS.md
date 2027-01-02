# Payments received, money owed and reminders (feature flag `payments.enabled`)

Status: built behind a switch that is **off by default** (D-137). Pankaj turns it on after testing.
Source: PM research 2026-12-06, feature #1 ("payments received and outstanding, WhatsApp reminders, UPI QR").
Mocks (the contract): `docs/mocks/payments-mocks-v1.html`.

## Why

A small seller issues invoices in Kartaa but tracks who has paid in a notebook or in their head. The research ranked
"who owes me what, and a quick nudge to pay" as the most asked-for next step after invoicing. It must stay simple:
record money as it comes in, see what is still owed, and send a polite reminder from the seller's own WhatsApp.

## What it is not

- Not accounting. A payment here is a business record beside the invoice. It is not a ledger posting, it does not
  change any GST return, and it never edits the invoice (CLAUDE.md rules 9 and 11: an invoice, a payment and a
  settlement are different records).
- Not a payment gateway. Kartaa never moves money. The UPI QR only lets the buyer pay the seller directly.
- Not automatic messaging. Kartaa sends nothing. The reminder opens WhatsApp on the seller's own phone or computer
  with the message typed in; the seller presses Send. No paid WhatsApp Business API (needs Pankaj's approval).

## The switch

- Refdata key `payments.enabled` (boolean, product row), `false` from 2026-12-06 in `refdata/values/payments.yaml`.
- While it is off: every payments route answers 404 (like an unknown page), `GET /b/{id}/payments/settings` answers
  `enabled: false` (other fields null) so the web hides the screens, the sidebar has no "Money owed", invoices show no Payments panel,
  finalize snapshots no UPI details, and newly issued invoices print no QR. An invoice finalized while the switch was on
  keeps its QR (it is part of the issued invoice), even if the switch is later turned off. Nothing else in the app
  changes.
- Demo: `./demo.sh --payments` (or `.\demo.ps1 -Payments`) turns it on in the demo's throwaway database only.
  It can be combined with `--finalize`. Staging and production stay off until Pankaj approves a refdata row.

## User stories and rules

### 1. Record a payment against an invoice

As the owner, an admin or a billing user (`documents.mark_paid`), on an issued invoice I press **Record payment**,
enter the amount, the date received, how it was paid (Cash, UPI, Bank transfer, Cheque, Card, Other), an optional
reference (UTR, cheque number; up to 60 characters) and an optional note (up to 300).

- P-1 Only an issued invoice takes a payment, practice or live. A credit note or debit note does not (it adjusts the
  invoice; its amount flows into the invoice's balance instead).
- P-2 Balance due = invoice total + debit notes against it - credit notes against it - payments not removed.
  All money is decimal (`numeric(18,2)` and Python `Decimal`), amounts are strings in the API, never floats.
- P-3 The amount is more than 0, at most 2 decimals, and **never more than the balance due** (`more_than_due`).
  Advance payments and money not tied to an invoice are out of scope for v1.
- P-4 The date is not in the future and not before the invoice date.
- P-5 A cancelled invoice has nothing due and takes no payment (`invoice_cancelled`). An invoice with payments
  can't be cancelled until they are removed (`has_payments`), so money received is never hidden by a cancel.
- P-6 Payments are insert-only. **Remove** writes a removal row with a reason (required, up to 300) beside the
  payment; the payment stays in the record and in the audit log. Removing twice is refused (`already_removed`).
- P-7 Idempotency-Key on record and remove: the same key and body give the same result once (a double tap or retry
  records one payment). Record and remove take the invoice's lock, so two payments made at once can't overpay.
- P-8 Every record and removal is audited (`payment.recorded`, `payment.removed`) with the payment id, invoice number,
  mode and date. Amounts stay out of the audit data (audit policy: no money values); the payment row itself holds the
  amount and is insert-only.
- P-9 The CA (`documents.view` only) sees payments and money owed but can't record or remove.

### 2. See what each invoice and customer still owes

- O-1 Invoice status: **Paid** (balance 0), **Part paid**, **Unpaid**; plus **Overdue** when the balance is more
  than 0 and the due date has passed. The due date is the invoice's own due date (from the customer's credit days at
  finalize), else the invoice date ("due on receipt").
- O-2 **Money owed** page (sidebar under Sell, `/b/{id}/receivables`): one row per customer with an open balance:
  name, GSTIN, open invoices, total owed, overdue, and the oldest overdue days. Cash sales with no customer are one
  row, "Cash sales". Totals at the top: total owed, overdue, and by age (not yet due, 1-30, 31-60, 61-90, over 90
  days past due). Sorted by most overdue first. A practice invoice counts and is labelled practice.
- O-3 Clicking a customer shows their open invoices (number, date, due date, total, received, balance, days
  overdue) with Record payment and Send reminder.
- O-4 Issued invoices list gets a Payment column (Paid / Part paid / Unpaid / Overdue), only when the switch is on.
- O-5 Figures are worked out on the server only; the page shows the server's strings.

### 3. Send a WhatsApp reminder

- W-1 **Send reminder** (on a customer row and on an open invoice) opens a dialog with a ready message:
  "Namaste <customer>, this is a reminder from <business> that <n> invoice(s) for Rs <balance> are due: <number>
  dated <date>, Rs <balance> (<days> days overdue) ... You can pay by UPI to <upi id>. Thank you." The seller can
  edit it.
- W-2 An optional WhatsApp number (10-digit Indian mobile, +91 added) can be typed; it is not saved. With no number,
  WhatsApp opens its own contact picker.
- W-3 **Open WhatsApp** opens `https://wa.me/<91number>?text=<message>` (or `https://wa.me/?text=...`) in a new tab.
  **Copy message** copies the text. Nothing is sent by Kartaa and nothing is stored.

### 4. UPI QR on the invoice PDF

- U-1 Settings > **Payments** (owner and admin, `settings.edit`): UPI ID (for example `shop@okhdfc`: 2 to 190
  letters, digits, dot, hyphen or underscore, then `@`, then the handle) and the name the buyer's app shows (up to
  100). Clearing the UPI ID turns the QR off.
- U-2 At finalize, while the switch is on and a UPI ID is saved, the UPI ID and name are copied onto the invoice
  (the print snapshot), like the seller's address. A finalized invoice never changes, so an invoice issued before the
  UPI ID was saved, or while the switch was off, has no QR; changing the UPI ID later doesn't change old invoices.
- U-3 The invoice PDF prints, beside the totals, a QR code with the UPI link `upi://pay?pa=<id>&pn=<name>&am=<invoice
  total>&cu=INR&tn=<invoice number>` and the words "Scan to pay Rs <total> by UPI to <id>". Not on credit notes,
  debit notes or cancelled invoices. The QR is drawn as vector boxes in the PDF (no image fetch: the renderer still
  fetches nothing).
- U-4 The QR is a convenience. It does not record a payment; the seller records it when the money arrives.
  The QR amount is the invoice total at issue: after a part payment, a buyer scanning the old PDF sees the full total
  and can change the amount in their UPI app before paying (the PDF can't change once issued).

### 5. Bank details on the invoice PDF (#990, D-233)

- B-1 The same settings page takes one bank account (owner and admin, `settings.edit`): account name, account number,
  IFSC and bank name, all four or none, with branch and account type (Current, Savings, Cash credit, Overdraft)
  optional. Every save shows the details once more and asks; so does Remove.
- B-2 The number (5 to 35 letters or digits) and the IFSC (four letters, a zero, six letters or digits) are tidied and
  their shape is checked. Whether the account or the branch exists, or is the seller's, is not checked.
- B-3 Copied onto the invoice at finalize like the UPI ID, so an issued invoice never changes. The UPI ID and the bank
  details don't depend on each other: the PDF prints the QR, the bank box, both or neither. Not on credit notes, debit
  notes or cancelled invoices.
- B-4 The bank box sits under the tax summary, left of the QR, so 15 items with both still fit on one page (tested).
- B-5 One account for now (`bank_accounts.MAX_ACCOUNTS`). Accounts are rows with a position, and the API, the print
  snapshot and the PDF input hold a list, so more accounts need that number raised and a place on the screen, and no
  change to stored data. The PDF input takes up to 3.
- B-6 The audit log says who saved or removed the details and when, never the details. Our support team, with access
  given, gets only the last 4 characters of the number. WhatsApp messages don't carry the details (Pankaj, 2027-01-01).

## API (all under `/api/v1/b/{business_id}`, 404 while the switch is off unless said)

| Method and path | Permission | What |
|---|---|---|
| `GET /payments/settings` | documents.view | `{enabled, upi_id, upi_name, version, bank_accounts}`; while off `enabled: false` and the rest null (never 404) |
| `PUT /payments/settings` | settings.edit | Saves UPI ID and name; If-Match version |
| `PUT /payments/bank-accounts/{position}` | settings.edit | Saves the bank details; `version` in the body, 0 for the first save |
| `DELETE /payments/bank-accounts/{position}?version=` | settings.edit | Removes them |
| `GET /documents/{id}/payments` | documents.view | The invoice's money: total, notes, received, balance, status, due date, days overdue, payments |
| `POST /documents/{id}/payments` | documents.mark_paid | Records a payment; Idempotency-Key; returns the invoice's money |
| `POST /payments/{payment_id}/remove` | documents.mark_paid | Removes a payment with a reason; Idempotency-Key |
| `GET /receivables` | documents.view | Totals, age buckets and one row per customer with an open balance |
| `GET /receivables/invoices?customer_id=&cash=` | documents.view | Open invoices for one customer (or cash sales) |
| `GET /documents` (existing) | documents.view | Each document gains `payment_status` (null while off) |

## Data (migration `sales` 202612061900)

- `sales.payments` (insert-only): id, business_id, document_id (invoice), amount `numeric(18,2) > 0`, received_on,
  mode, reference, note, recorded_by, recorded_at. RLS per business; support read.
- `sales.payment_removals` (insert-only): payment_id unique, reason, removed_by, removed_at.
- `sales.payment_settings`: business_id primary key, upi_id, upi_name, version, updated_by, updated_at. RLS.
- `sales.bank_accounts` (migration 202701011330): business_id and position primary key, the six details, version,
  updated_by, updated_at. RLS. In Download all your data, and deleted when a closed business is erased.
- Data stays in the same Mumbai database as invoices (D-094). Phone numbers typed for reminders are never stored.

## Acceptance criteria

1. With the switch off, every new route is 404, settings say `enabled: false`, no new UI shows, and finalize and the
   PDF are byte-for-byte what they were (no `upi` in the snapshot or render input).
2. With it on, a billing user records 40.00 then 60.00 against a 100.00 invoice: Part paid, then Paid, balance 0.00;
   a third payment of 0.01 is refused `more_than_due`.
3. A credit note of 20.00 on a 100.00 invoice leaves 80.00 due; a debit note of 10.00 raises it to 90.00.
4. Removing a payment needs a reason, leaves both rows, restores the balance, and can't be done twice.
5. The same Idempotency-Key twice records one payment.
6. A CA reads payments and money owed but gets 404 on record and remove; another business gets 404 on everything.
7. A cancelled invoice takes no payment; an invoice with payments can't be cancelled.
8. Money owed lists customers with open balances, oldest overdue first, with correct age buckets.
9. With a UPI ID saved and the switch on, a newly finalized invoice's PDF render input has the UPI block and QR
   matrix; a credit note and a cancelled invoice's do not.
10. The reminder dialog builds the wa.me link with the encoded message and the optional number.

## Out of scope (later)

Advance or unallocated payments and splitting one payment across invoices; storing a customer's WhatsApp number;
automatic or scheduled reminders and the WhatsApp Business API (paid, Pankaj's approval); payment links from a
gateway (Razorpay); bank statement matching; customer statements PDF; TDS deducted by the buyer.

## Limitations

- Money owed and a customer's open invoices are worked out on each request from every issued invoice of the business
  (one query, summed in the database). That is fine for the expected size (thousands of invoices) but has no
  cache yet. Since #796 the screen asks for a page of customers and can sort them, but the server still works out every
  customer first, because the totals need them all; a later change can add a summary table (OQ-PAY-5).
