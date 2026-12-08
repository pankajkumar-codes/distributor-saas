"""Flipkart's "Settled transactions" report (#650, docs/PAYOUTS.md): what Flipkart paid a seller, order item by order item.

A pure reader, built the same way as the Meesho one (`payouts_meesho.py`). It takes the uploaded workbook (or a zip
holding exactly one) and returns the payout lines, or refuses the whole file with a code. Nothing is guessed
(CLAUDE.md 10, 12):

- The layout is checked whole before any row is read: the 16 sheets, and on the Orders sheet the group headings
  (row 1) and the 76 column names (row 2), exactly as in the five real files Pankaj sent (July to November 2026).
  Any other layout is refused as `layout_changed`.
- Columns are read by position, which that check pins down.
- Flipkart's Bank Settlement Value is SUM(J:R) (its own heading says so), and Taxes (O) is TCS + TDS + GST on MP
  Fees (AK + AL + AM). A line where either fails to the paisa is kept but held and is in no total. Taxes is kept in
  its three parts, so TCS and TDS can be totalled on their own.
- A line is an order item paid in one NEFT payment, so the key is Order item ID plus NEFT ID. Flipkart writes
  "ZERO_PAYMENT_ADVICE" as the NEFT ID of a settlement that moved no money; it is kept like any other.
- Some rows carry only Flipkart's leftover formula cells at the far right (no NEFT ID, no order item, no amount).
  They are not lines and are skipped.
- The other 13 sheets (ads, storage, services, fines, rebates, TCS recovery, TDS, GST details) hold charges that are
  not tied to an order line. Their layout was empty or near-empty in the real files, so their data rows are only
  counted, and the file says so.

Kartaa never treats a payout as a sale (CLAUDE.md 11): these lines sit beside the GST data and change nothing in it.
Personal data: the report has no buyer names or addresses; the product sub-category and invoice ids are not kept.
"""

import re
import string
from dataclasses import replace
from decimal import Decimal, InvalidOperation

from .parsing import FileRejected, read_table, sheet_names
from .payouts_meesho import CENT, TEXT_WIDTH, Line, Parsed, Refused, _date, _money, _text, _workbook

MARKETPLACE = "flipkart"
REPORT = "settled_transactions"

ORDER_SHEET = "Orders"
SHEETS = (
    "Report Help", "Summary of report", ORDER_SHEET, "MP Fee Rebate", "Non_Order_SPF", "Storage_Recall",
    "Value Added Services", "Support Services Services", "Fines", "Google Ads Services", "Review Accelerator Services",
    "Insight Subscription Services", "Ads", "TCS_Recovery", "TDS", "GST_Details",
)
# Read for a count only, never for money. Each has two heading rows (group headings, column names) like Orders.
OTHER_SHEETS = SHEETS[SHEETS.index(ORDER_SHEET) + 1:]
HEADER_ROWS = 2  # group headings, column names; the lines start under them

# Orders, row 2: the column names, in order, as the cells read once trimmed. Checked against the real files.
COLUMNS = (
    "NEFT ID", "Neft Type", "Payment Date", "Bank Settlement Value (Rs.) \n= SUM(J:R)",
    "Input GST + TCS Credits (Rs.)\n[GST+TCS]", "Income Tax Credits (Rs.)\n[TDS]", "",
    "Order ID", "Order item ID", "Sale Amount (Rs.)", "Total Offer Amount (Rs.)", "My share (Rs.)",
    "Customer Add-ons Amount (Rs.)", "Marketplace Fee (Rs.)\n= SUM (V:AI)", "Taxes (Rs.)", "Offer Adjustments (Rs.)",
    "Protection Fund (Rs.)", "Refund (Rs.)", "",
    "Tier", "Commission Rate (%)", "Commission (Rs.)", "Fixed Fee  (Rs.)", "Collection Fee (Rs.)",
    "Pick And Pack Fee (Rs.)", "Shipping Fee (Rs.)", "Reverse Shipping Fee (Rs.)",
    "No Cost Emi Fee Reimbursement(Rs.)", "Installation Fee (Rs.)", "Tech Visit Fee (Rs.)",
    "Uninstallation & Packaging Fee (Rs.)", "Customer Add-ons Amount Recovery (Rs.)", "Franchise Fee (Rs.)",
    "Shopsy Marketing Fee (Rs.)", "Product Cancellation Fee (Rs.)", "",
    "TCS (Rs.)", "TDS (Rs.)", "GST on MP Fees (Rs.)", "",
    "Offer amount settled as Discount in MP Fee (Rs.)", "Item GST Rate (%)",
    "Discount in MP fees (Rs.) \n[AO/(1+AP/100)]", "GST on Discount (Rs.) \n[18%*AQ]",
    "Total Discount in MP Fee (Rs.) \n[AQ + AR]", "Offer Adjustment (Rs.) \n[AS+AO]", "",
    "Dead Weight (kgs)", "Length*Breadth*Height", "Volumetric Weight (kgs)", "Chargeable Weight Source",
    "Chargeable Weight Type", "Chargeable Wt. Slab (In Kgs)", "Shipping Zone", "",
    "Order Date", "Dispatch Date", "Fulfilment Type", "Seller SKU", "Quantity", "Product Sub Category",
    "Additional Information", "Return Type", "Shopsy Order", "Item Return Status", "",
    "Invoice ID", "Invoice Date", "",
    "Sale Amount", "Total Offer Amount", "", "", "My Share", "", "",
)
# Row 1: the group headings over the columns; the cells between them are blank.
_GROUP_AT = {"NEFT ID": "Payment Details", "Order ID": "Transaction Summary", "Tier": "Marketplace Fees",
             "TCS (Rs.)": "Taxes", "Offer amount settled as Discount in MP Fee (Rs.)": "Offer Adjustments",
             "Dead Weight (kgs)": "Shipping Details", "Order Date": "Order Details",
             "Invoice ID": "Buyer Invoice Details", "Sale Amount": "Buyer Sale Details"}
GROUPS = tuple(_GROUP_AT.get(name, "") for name in COLUMNS)


def _letter(index: int) -> str:
    """The spreadsheet letter of a 0-based column index: 0 is A, 26 is AA."""
    text = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, len(string.ascii_uppercase))
        text = string.ascii_uppercase[rest] + text
    return text


def _at(name: str) -> int:
    return COLUMNS.index(name)


NEFT, NEFT_TYPE, PAYMENT_DATE, SETTLEMENT, ORDER, ITEM, TAXES, ORDER_DATE, DISPATCH_DATE, FULFILMENT, SKU, QUANTITY, \
    GST_RATE, RETURN_TYPE, RETURN_STATUS = (_at(n) for n in (
        "NEFT ID", "Neft Type", "Payment Date", "Bank Settlement Value (Rs.) \n= SUM(J:R)", "Order ID",
        "Order item ID", "Taxes (Rs.)", "Order Date", "Dispatch Date", "Fulfilment Type", "Seller SKU", "Quantity",
        "Item GST Rate (%)", "Return Type", "Item Return Status"))
# The parts of the Bank Settlement Value, J to R by Flipkart's own heading, with Taxes (O) kept as its three parts.
_SUM_FROM, _SUM_TO = _at("Sale Amount (Rs.)"), _at("Refund (Rs.)")
_TAX_PARTS = tuple(_at(n) for n in ("TCS (Rs.)", "TDS (Rs.)", "GST on MP Fees (Rs.)"))
PARTS = {_letter(i): i for i in [*range(_SUM_FROM, _SUM_TO + 1), *_TAX_PARTS] if i != TAXES}
# The parts Kartaa names on its own; every other part is a fee, offer, charge or adjustment, as Flipkart signs it.
NAMED = {_letter(_SUM_FROM): "sale_amount", _letter(_SUM_TO): "return_amount", _letter(_TAX_PARTS[0]): "tcs",
         _letter(_TAX_PARTS[1]): "tds", _letter(_at("Protection Fund (Rs.)")): "compensation"}
_ORDER_ITEM = re.compile(r"^[0-9]{6,30}$")
_ORDER_ID = re.compile(r"^[A-Z]{2}[0-9]{6,30}$")
NOT_GIVEN = "NA"  # Flipkart's word for an empty cell in the order details


def _given(value: str) -> str:
    return "" if value == NOT_GIVEN else value


def _line(row_number: int, c: list[str]) -> Line:
    hold = None
    parts: dict[str, Decimal] = {}
    final = taxes = gst = qty = None
    payment = ordered = dispatched = None
    try:
        parts = {k: _money(c[i]) for k, i in PARTS.items()}
        final = _money(c[SETTLEMENT]) if c[SETTLEMENT] else None
        taxes = _money(c[TAXES])
        gst = _money(_given(c[GST_RATE])) if _given(c[GST_RATE]) else None
        qty = _money(_given(c[QUANTITY])) if _given(c[QUANTITY]) else None
    except InvalidOperation:
        hold = "bad_amount"
    try:
        payment = _date(c[PAYMENT_DATE])
        ordered, dispatched = _date(_given(c[ORDER_DATE])), _date(_given(c[DISPATCH_DATE]))
    except ValueError:
        hold = hold or "bad_date"
    item, neft, order = c[ITEM] or None, c[NEFT] or None, c[ORDER] or None
    if hold is None:
        if item is None or not _ORDER_ITEM.match(item) or (order is not None and not _ORDER_ID.match(order)):
            hold = "no_sub_order"
        elif neft is None or len(neft) > TEXT_WIDTH:
            hold = "no_transaction"
        elif payment is None:
            hold = "no_payment_date"
        elif final is None:
            hold = "no_settlement"
        elif sum(parts.values(), Decimal()).quantize(CENT) != final.quantize(CENT):
            hold = "parts_dont_add_up"
        elif sum((parts[_letter(i)] for i in _TAX_PARTS), Decimal()).quantize(CENT) != taxes.quantize(CENT):
            hold = "parts_dont_add_up"
    named = {NAMED[k]: v for k, v in parts.items() if k in NAMED}
    fees = sum((v for k, v in parts.items() if k not in NAMED), Decimal()) if parts else None
    return_type = _given(c[RETURN_TYPE])
    return Line(
        row=row_number, sub_order=item, transaction_id=_text(neft or ""), payment_date=payment,
        order_date=ordered, dispatch_date=dispatched, status=_text(_given(c[RETURN_STATUS])),
        price_type=_text(c[NEFT_TYPE]), order_source=_text(_given(c[FULFILMENT])), sku=_text(c[SKU]),
        catalog_id=None, gst_percent=gst, quantity=qty, final_settlement=final, fees=fees,
        sale_amount=named.get("sale_amount"), return_amount=named.get("return_amount"), tcs=named.get("tcs"),
        tds=named.get("tds"), compensation=named.get("compensation"), claims=None, recovery=None,
        parts={k: str(v.quantize(CENT)) for k, v in parts.items()},
        reasons={"Return Type": return_type[:TEXT_WIDTH]} if return_type else {},
        hold=hold, order_id=_text(order or ""),
    )


def _cells(table, index: int, width: int) -> list[str]:
    row = table.rows[index] if index < len(table.rows) else []
    return [(c or "").strip() for c in list(row) + [""] * (width - len(row))][:width]


def _check_layout(table) -> None:
    width = len(COLUMNS)
    if len(table.rows) < HEADER_ROWS:
        raise Refused("layout_changed")
    if any(len(r) > width and any((x or "").strip() for x in r[width:]) for r in table.rows[:HEADER_ROWS]):
        raise Refused("layout_changed")  # a column added at the end
    groups, names = (tuple(_cells(table, i, width)) for i in range(HEADER_ROWS))
    if (groups, names) != (GROUPS, tuple(n.strip() for n in COLUMNS)):
        raise Refused("layout_changed")


def _count_rows(content: bytes, name: str, sheet: str) -> int:
    rows = read_table(content, name, sheet=sheet).rows
    return len([r for r in rows[HEADER_ROWS:] if any((c or "").strip() for c in r)])


# A row is a line only if something left of the Buyer Sale Details group is filled: those last columns hold leftover
# formula cells on rows that are otherwise empty.
_LINE_WIDTH = _at("Sale Amount")


def parse(content: bytes, file_name: str, *, max_lines: int, max_entries: int, max_inflate_bytes: int) -> Parsed:
    """The payout lines in one Flipkart Settled transactions file, or Refused. `max_lines` caps the lines read: a
    bigger file is refused, never cut short."""
    workbook, name = _workbook(content, file_name, max_entries, max_inflate_bytes)
    try:
        if tuple(sheet_names(workbook)) != SHEETS:
            raise Refused("layout_changed")
        orders = read_table(workbook, name, sheet=ORDER_SHEET)
        _check_layout(orders)
        other = {s: _count_rows(workbook, name, s) for s in OTHER_SHEETS}
    except FileRejected as exc:
        raise Refused("not_flipkart_settlement") from exc

    width = len(COLUMNS)
    lines: list[Line] = []
    for index in range(HEADER_ROWS, len(orders.rows)):
        c = _cells(orders, index, width)
        if not any(c[:_LINE_WIDTH]):
            continue
        if len(lines) >= max_lines:
            raise Refused("too_many_lines")
        lines.append(_line(index + 1, c))

    seen: dict[tuple[str, str], list[int]] = {}
    for i, ln in enumerate(lines):
        if ln.hold is None:
            seen.setdefault((ln.sub_order, ln.transaction_id), []).append(i)
    for indexes in seen.values():
        if len(indexes) > 1:  # one order item twice in one payment: never merged or picked, both held
            for i in indexes:
                lines[i] = replace(lines[i], hold="same_line_twice")

    dates = [ln.payment_date for ln in lines if ln.payment_date]
    return Parsed(lines=lines, other_counts={k: v for k, v in other.items() if v},
                  period_from=min(dates) if dates else None, period_to=max(dates) if dates else None)
