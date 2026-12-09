"""Amazon's Date Range "Transaction" report (#678, docs/PAYOUTS.md): every amount Amazon posted to a seller's account.

A pure reader, built the same way as the Meesho and Flipkart ones. It takes the uploaded CSV (or a zip holding exactly
one) and returns the payout lines, or refuses the whole file with a code. Nothing is guessed (CLAUDE.md 10, 12):

- The layout is checked whole before any row is read: the 13 explanation lines Amazon writes above the table and the
  29 column names, exactly as in the five real files Pankaj sent (July to November 2026). Any other layout is refused
  as `layout_changed`. (The Summary report is a PDF and is refused as `file_type`.)
- Each row's `total` is the sum of its 13 amount columns, product sales to other. A row where it is not, to the paisa,
  is kept but held and is in no total. All 65 real rows added up.
- A row has no Amazon id of its own. Its key is a hash of what identifies it (posted time, settlement id, type, order
  id, SKU, description and total), so a re-download gives the same keys and the same row twice in one file is held.
  The Amazon order id is kept as `order_id`, the settlement id as the transaction.
- A Transfer row is money Amazon sent to the bank, not money earned: it is kept, with its amount as a part, but its
  settlement is 0 so the month's total is what was earned, not what moved.
- Posted times are UTC; the payment date is the posted day in India time, so a transfer at 11:44 pm UTC falls on the
  Indian day it reached the bank.

Kartaa never treats a payout as a sale (CLAUDE.md 11): these lines sit beside the GST data and change nothing in it.
Personal data: buyer city, state and PIN code are not kept, nor an order's product description.
"""

import csv
import hashlib
import io
import re
from dataclasses import replace
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from .parsing import FileRejected, open_zip
from .payouts_meesho import CENT, TEXT_WIDTH, Line, Parsed, Refused, _money, _text

MARKETPLACE = "amazon"
REPORT = "transactions"
INDIA = ZoneInfo("Asia/Kolkata")

# The lines above the table, as Amazon writes them. Checked against the real files.
PREAMBLE = (
    "Includes Amazon Marketplace, Fulfillment by Amazon (FBA), and Amazon Webstore transactions",
    "All amounts in INR, unless specified",
    "Definitions:",
    "Date/Time: Posted date/time of the transaction",
    "Total sales tax liable:Includes GST or sales tax collected from buyers for product sales, shipping, and gift wrap.",
    "TCS-CGST:Tax Collected at Source from Central GST",
    "TCS-SGST:Tax Collected at Source from State GST",
    "TCS-IGST:Tax Collected at Source from Integrated GST",
    "TDS (Section 194-O): Tax Deducted at Source under Section 194-O of Income tax Act, 1961",
    "Selling fees: Includes variable closing fees and referral fees.",
    "Other transaction fees: Includes shipping chargebacks, shipping holdbacks, and sales tax collection fees.",
    'Other: Includes non-order transaction amounts. For more details, see the "Type" and "Description" columns for each'
    " order ID.",
    "Note: Reports with start date of 1 Jan 2025 or later are indexed by posted date, include both released and deferred"
    " transactions and have two new columns. You may need to update integrations or third-party mappings.",
)
COLUMNS = (
    "date/time", "settlement id", "type", "order id", "Sku", "description", "quantity", "marketplace", "account type",
    "fulfillment", "order city", "order state", "order postal", "product sales", "shipping credits",
    "gift wrap credits", "promotional rebates", "Total sales tax liable(GST before adjusting TCS)", "TCS-CGST",
    "TCS-SGST", "TCS-IGST", "TDS (Section 194-O)", "selling fees", "fba fees", "other transaction fees", "other",
    "total", "Transaction Status", "Transaction Release Date",
)
# The amount columns whose sum is `total`, and what Kartaa calls each group.
PARTS = COLUMNS[COLUMNS.index("product sales"):COLUMNS.index("total")]
SALE = ("product sales", "shipping credits", "gift wrap credits", "promotional rebates",
        "Total sales tax liable(GST before adjusting TCS)")
TCS = ("TCS-CGST", "TCS-SGST", "TCS-IGST")
TDS = ("TDS (Section 194-O)",)
FEES = ("selling fees", "fba fees", "other transaction fees")
OTHER = "other"
REFUND, TRANSFER, CLAIM = "Refund", "Transfer", "SAFE-T Reimbursement"
ORDER_ROWS = ("Order", "Refund")  # rows whose description is the product name, which is not kept
TRANSFER_PART = "transfer_to_bank"

_AT = {name: i for i, name in enumerate(COLUMNS)}
_ORDER_ID = re.compile(r"^[0-9]{3}-[0-9]{7}-[0-9]{7}$")
_SETTLEMENT = re.compile(r"^[0-9]{1,30}$")
_POSTED = "%d %b %Y %I:%M:%S %p UTC"


def _posted(value: str) -> datetime | None:
    """Amazon's posted time, as an aware UTC datetime. Amazon writes September as "Sept"."""
    if not value:
        return None
    return datetime.strptime(value.replace(" Sept ", " Sep "), _POSTED).replace(tzinfo=timezone.utc)


def _india_day(value: str) -> date | None:
    moment = _posted(value)
    return None if moment is None else moment.astimezone(INDIA).date()


def _key(c: list[str]) -> str:
    """A row's key: Amazon gives none, so it is a hash of what identifies the row. 40 hex characters."""
    named = ("date/time", "settlement id", "type", "order id", "Sku", "description", "total")
    return hashlib.sha256("\x1f".join(c[_AT[n]] for n in named).encode()).hexdigest()[:40]


def _sum(parts: dict[str, Decimal], names) -> Decimal:
    return sum((parts[n] for n in names), Decimal())


def _line(row_number: int, c: list[str]) -> Line:
    hold = None
    parts: dict[str, Decimal] = {}
    total = qty = None
    paid = None
    released = c[_AT["Transaction Release Date"]]
    try:
        parts = {n: _money(c[_AT[n]]) for n in PARTS}
        total = _money(c[_AT["total"]]) if c[_AT["total"]] else None
        qty = _money(c[_AT["quantity"]]) if c[_AT["quantity"]] else None
    except InvalidOperation:
        hold = "bad_amount"
    try:
        paid = _india_day(c[_AT["date/time"]])
        _posted(released)
    except ValueError:
        hold = hold or "bad_date"
    kind, order, settlement = c[_AT["type"]], c[_AT["order id"]] or None, c[_AT["settlement id"]] or None
    if hold is None:
        if order is not None and not _ORDER_ID.match(order):
            hold = "no_sub_order"
        elif settlement is None or not _SETTLEMENT.match(settlement):
            hold = "no_transaction"
        elif paid is None:
            hold = "no_payment_date"
        elif total is None:
            hold = "no_settlement"
        elif _sum(parts, PARTS).quantize(CENT) != total.quantize(CENT):
            hold = "parts_dont_add_up"
    named: dict[str, Decimal | None] = dict.fromkeys(
        ("sale_amount", "return_amount", "tcs", "tds", "fees", "claims"), None)
    final = total
    shown = {n: v for n, v in parts.items() if v}
    if parts:
        sale = _sum(parts, SALE)
        named["return_amount" if kind == REFUND else "sale_amount"] = sale
        named["tcs"], named["tds"] = _sum(parts, TCS), _sum(parts, TDS)
        other = parts[OTHER]
        named["fees"] = _sum(parts, FEES) + (Decimal() if kind in (CLAIM, TRANSFER) else other)
        named["claims"] = other if kind == CLAIM else Decimal()
        if kind == TRANSFER and total is not None:
            final = Decimal()  # money moved to the bank, not earned: kept as a part only
            shown = {TRANSFER_PART: total}
    reasons = {"Transaction Status": c[_AT["Transaction Status"]][:TEXT_WIDTH]}
    if released:
        reasons["Transaction Release Date"] = released[:TEXT_WIDTH]
    if kind not in ORDER_ROWS and c[_AT["description"]]:
        reasons["description"] = c[_AT["description"]][:TEXT_WIDTH]
    return Line(
        row=row_number, sub_order=_key(c), transaction_id=settlement, payment_date=paid, order_date=None,
        dispatch_date=None, status=_text(c[_AT["Transaction Status"]]), price_type=_text(kind),
        order_source=_text(c[_AT["fulfillment"]]), sku=_text(c[_AT["Sku"]]), catalog_id=None, gst_percent=None,
        quantity=qty, final_settlement=final, compensation=None, recovery=None, **named,
        parts={k: str(v.quantize(CENT)) for k, v in shown.items()}, reasons=reasons, hold=hold, order_id=order,
    )


def _csv(content: bytes, file_name: str, max_entries: int, max_inflate_bytes: int) -> list[list[str]]:
    name = file_name.lower()
    if name.endswith(".zip"):
        try:
            entries = open_zip(content, accepts=lambda n: n.lower().endswith(".csv"), max_entries=max_entries,
                               max_inflate_bytes=max_inflate_bytes)
        except FileRejected as exc:
            raise Refused("bad_zip") from exc
        if len(entries) != 1:
            raise Refused("bad_zip")
        content = entries[0][1]
    elif not name.endswith(".csv"):
        raise Refused("file_type")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise Refused("not_amazon_transactions") from exc
    return list(csv.reader(io.StringIO(text, newline="")))


def parse(content: bytes, file_name: str, *, max_lines: int, max_entries: int, max_inflate_bytes: int) -> Parsed:
    """The payout lines in one Amazon Date Range Transaction report, or Refused. `max_lines` caps the lines read: a
    bigger file is refused, never cut short."""
    try:
        rows = _csv(content, file_name, max_entries, max_inflate_bytes)
    except csv.Error as exc:
        raise Refused("not_amazon_transactions") from exc
    head = len(PREAMBLE)
    if len(rows) <= head or [r[0] if len(r) == 1 else None for r in rows[:head]] != list(PREAMBLE):
        if rows and rows[0][:1] == [PREAMBLE[0]]:
            raise Refused("layout_changed")
        raise Refused("not_amazon_transactions")
    if tuple(rows[head]) != COLUMNS:
        raise Refused("layout_changed")

    width = len(COLUMNS)
    lines: list[Line] = []
    for index in range(head + 1, len(rows)):
        c = [x.strip() for x in rows[index]]
        if not any(c):
            continue
        if len(c) != width:
            raise Refused("layout_changed")
        if len(lines) >= max_lines:
            raise Refused("too_many_lines")
        lines.append(_line(index + 1, c))

    seen: dict[tuple[str, str | None], list[int]] = {}
    for i, ln in enumerate(lines):
        if ln.hold is None:
            seen.setdefault((ln.sub_order, ln.transaction_id), []).append(i)
    for indexes in seen.values():
        if len(indexes) > 1:  # the very same row twice: never merged or picked, both held
            for i in indexes:
                lines[i] = replace(lines[i], hold="same_line_twice")

    dates = [ln.payment_date for ln in lines if ln.payment_date]
    return Parsed(lines=lines, other_counts={},
                  period_from=min(dates) if dates else None, period_to=max(dates) if dates else None)
