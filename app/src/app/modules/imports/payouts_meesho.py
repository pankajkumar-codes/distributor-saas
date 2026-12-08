"""Meesho's "Payments to date" file (#647, docs/PAYOUTS.md): what Meesho paid a seller, order line by order line.

A pure reader. It takes the uploaded bytes (the zip Meesho gives, or the workbook inside it) and returns the payout
lines, or refuses the whole file with a code. Nothing is guessed (CLAUDE.md 10, 12):

- The layout is checked whole before any row is read: the five sheets, the 43 column names on Order Payments and the
  row of Meesho's own column letters under them, exactly as in the seven real files Pankaj sent (June to December
  2026). Any other layout is refused as `layout_changed`, so a changed report never feeds the totals quietly.
- Columns are read by position, which that check pins down. Names alone cannot be used: two columns are both called
  "Fixed Fee (Incl. GST)".
- Every amount is text in the file and becomes an exact Decimal. Meesho's Final Settlement Amount is the sum of 18
  parts (its own formula row says which); a line where it is not, to the paisa, is kept but held and is in no total.
- A line is a sub-order paid in one transaction. The same sub-order can come back in a later payment with another
  Transaction ID (an adjustment after a return or RTO), so the key is sub-order number plus Transaction ID.
- The Ads Cost, Referral Payments and Compensation and Recovery sheets were empty in every real file, so their
  layout is not known well enough to read. Their data rows are only counted, and the file says so.

Kartaa never treats a payout as a sale (CLAUDE.md 11): these lines sit beside the GST data and change nothing in it.
Personal data: the file has no buyer names or addresses; the product name is not kept.
"""

import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from .parsing import FileRejected, open_zip, read_table, sheet_names

MARKETPLACE = "meesho"
REPORT = "payments_to_date"
CENT = Decimal("0.01")

ORDER_SHEET = "Order Payments"
SHEETS = ("Disclaimer", ORDER_SHEET, "Ads Cost", "Referral Payments", "Compensation and Recovery")
# Read for a count only, never for money: each sheet and how many heading rows sit above its lines (a title, the column
# names and, on Ads Cost, a row of letters like Order Payments has).
OTHER_SHEETS = {"Ads Cost": "letters", "Referral Payments": "names", "Compensation and Recovery": "names"}
NO_DATA = "No data is available for these dates."

# Order Payments, row 2: the column names, in order. Checked against the real files; see the module note.
COLUMNS = (
    "Sub Order No", "Order Date", "Dispatch Date", "Product Name", "Supplier SKU", "Catalog ID", "Order source",
    "Live Order Status", "Product GST %", "Listing Price (Incl. taxes)", "Quantity", "Transaction ID", "Payment Date",
    "Final Settlement Amount", "Price Type", "Total Sale Amount (Incl. Shipping & GST)",
    "Total Sale Return Amount (Incl. Shipping & GST)", "Fixed Fee (Incl. GST)", "Warehousing fee (inc Gst)",
    "Return premium (incl GST)", "Return premium (incl GST) of Return", "Meesho Commission Percentage",
    "Meesho Commission (Incl. GST)", "Meesho gold platform fee (Incl. GST)", "Meesho mall platform fee (Incl. GST)",
    "Fixed Fee (Incl. GST)", "Warehousing fee (Incl. GST)", "Return Shipping Charge (Incl. GST)",
    "GST Compensation (PRP Shipping)", "Shipping Charge (Incl. GST)", "Other Support Service Charges (Excl. GST)",
    "Waivers (Excl. GST)", "Net Other Support Service Charges (Excl. GST)", "GST on Net Other Support Service Charges",
    "TCS", "TDS Rate %", "TDS", "Compensation", "Claims", "Recovery", "Compensation Reason", "Claims Reason",
    "Recovery Reason",
)
# Order Payments, row 3: Meesho's letter for each column, or its formula. Kept as the file writes it.
LETTERS = (
    "", "", "", "", "", "", "Track which orders came from ads", "", "A", "", "", "", "",
    "(B + C + G + H + I + L + Q + R + S + T + U + V + W + Y + AA + AD + AF + AX)", "", "B", "C", "AD", "AF", "U", "V",
    "F", "G = - (B + C) * F", "AX", "AA", "AC", "AG", "H", "W", "I", "J", "K", "L = J + K", "P = L * 18 / 100",
    "Q = - 1% of (B + C + U + V) / (1 + A)", "X", "T = - X% of (B + C + U + V) / (1 + A)", "R", "Y", "S", "", "", "",
)
# Row 1: the group headings over the columns; the cells between them are blank.
_GROUP_AT = {"Sub Order No": "Order Related Details", "Transaction ID": "Payment Details",
             "Price Type": "Revenue Details", "Meesho Commission Percentage": "Deductions",
             "Other Support Service Charges (Excl. GST)": "Other Charges", "TCS": "TCS & TDS",
             "Compensation": "Recovery, Claims and Compensation Details"}
GROUPS = tuple(_GROUP_AT.get(name, "") for name in COLUMNS)
HEADER_ROWS = 3  # group headings, column names, Meesho's letters; the lines start under them

SUB_ORDER, ORDER_DATE, DISPATCH_DATE, SKU, CATALOG, SOURCE, STATUS, GST_PCT, QUANTITY, TRANSACTION, PAYMENT_DATE, \
    FINAL, PRICE_TYPE = (COLUMNS.index(n) for n in (
        "Sub Order No", "Order Date", "Dispatch Date", "Supplier SKU", "Catalog ID", "Order source",
        "Live Order Status", "Product GST %", "Quantity", "Transaction ID", "Payment Date", "Final Settlement Amount",
        "Price Type"))
REASONS = tuple(COLUMNS.index(n) for n in ("Compensation Reason", "Claims Reason", "Recovery Reason"))
# The parts of the Final Settlement Amount: the letters in Meesho's own formula over that column (row 3).
_FORMULA = LETTERS[FINAL].strip("()").split(" + ")
_LETTER_AT = {v.split(" =")[0]: i for i, v in enumerate(LETTERS) if re.fullmatch(r"[A-Z]{1,2}( = .*)?", v)}
PARTS = {letter: _LETTER_AT[letter] for letter in _FORMULA}
# The parts Kartaa names on its own; every other part is a fee, charge or fee adjustment.
NAMED = {"B": "sale_amount", "C": "return_amount", "Q": "tcs", "T": "tds", "R": "compensation", "Y": "claims",
         "S": "recovery"}
TEXT_WIDTH = 120  # sku, catalog id, status, source, price type and reasons are cut to this; never amounts or ids
_SUB_ORDER = re.compile(r"^[0-9]{6,30}_[0-9]{1,4}$")
_DATES = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d")
_NUMBER = re.compile(r"^-?[0-9]+(\.[0-9]+)?$")


class Refused(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Line:
    row: int  # the row on the Order Payments sheet, as a spreadsheet numbers it
    sub_order: str | None
    transaction_id: str | None
    payment_date: date | None
    order_date: date | None
    dispatch_date: date | None
    status: str | None  # Meesho's Live Order Status: Delivered, RTO, Return, Cancelled or blank
    price_type: str | None
    order_source: str | None
    sku: str | None
    catalog_id: str | None
    gst_percent: Decimal | None
    quantity: Decimal | None
    final_settlement: Decimal | None
    sale_amount: Decimal | None
    return_amount: Decimal | None
    fees: Decimal | None  # the other 11 parts together: fees, charges and their adjustments, as Meesho signs them
    tcs: Decimal | None
    tds: Decimal | None
    compensation: Decimal | None
    claims: Decimal | None
    recovery: Decimal | None
    parts: dict[str, str]  # every part by Meesho's letter, as a 2-place string, so each total traces back
    reasons: dict[str, str]
    hold: str | None  # why the line is in no total, or None
    order_id: str | None = None  # Flipkart's Order ID; Meesho's sub-order number already names its order


@dataclass
class Parsed:
    lines: list[Line]
    other_counts: dict[str, int] = field(default_factory=dict)  # data rows on the sheets not read for money
    period_from: date | None = None
    period_to: date | None = None


def _cells(table, index: int, width: int) -> list[str]:
    row = table.rows[index] if index < len(table.rows) else []
    return [(c or "").strip() for c in list(row) + [""] * (width - len(row))][:width]


def _workbook(content: bytes, file_name: str, max_entries: int, max_inflate_bytes: int) -> tuple[bytes, str]:
    name = file_name.lower()
    if name.endswith(".xlsx"):
        return content, file_name
    if not name.endswith(".zip"):
        raise Refused("file_type")
    try:
        entries = open_zip(content, accepts=lambda n: n.lower().endswith(".xlsx"), max_entries=max_entries,
                           max_inflate_bytes=max_inflate_bytes)
    except FileRejected as exc:
        raise Refused("bad_zip") from exc
    if len(entries) != 1:
        raise Refused("bad_zip")
    inner, data = entries[0]
    return data, inner


def _date(value: str) -> date | None:
    if not value:
        return None
    for fmt in _DATES:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    raise ValueError(value)


def _money(value: str) -> Decimal:
    if value == "":
        return Decimal()
    if not _NUMBER.match(value):
        raise InvalidOperation(value)
    return Decimal(value)


def _text(value: str) -> str | None:
    return value[:TEXT_WIDTH] or None


def _line(row_number: int, c: list[str]) -> Line:
    hold = None
    parts: dict[str, Decimal] = {}
    final = gst = qty = None
    payment = ordered = dispatched = None
    try:
        parts = {k: _money(c[i]) for k, i in PARTS.items()}
        final = _money(c[FINAL]) if c[FINAL] else None
        gst = _money(c[GST_PCT]) if c[GST_PCT] else None
        qty = _money(c[QUANTITY]) if c[QUANTITY] else None
    except InvalidOperation:
        hold = "bad_amount"
    try:
        payment, ordered, dispatched = _date(c[PAYMENT_DATE]), _date(c[ORDER_DATE]), _date(c[DISPATCH_DATE])
    except ValueError:
        hold = hold or "bad_date"
    sub_order, transaction = c[SUB_ORDER] or None, c[TRANSACTION] or None
    if hold is None:
        if sub_order is None or not _SUB_ORDER.match(sub_order):
            hold = "no_sub_order"
        elif transaction is None or len(transaction) > TEXT_WIDTH:
            hold = "no_transaction"
        elif payment is None:
            hold = "no_payment_date"
        elif final is None:
            hold = "no_settlement"
        elif sum(parts.values(), Decimal()).quantize(CENT) != final.quantize(CENT):
            hold = "parts_dont_add_up"
    named = {NAMED[k]: v for k, v in parts.items() if k in NAMED}
    fees = sum((v for k, v in parts.items() if k not in NAMED), Decimal()) if parts else None
    return Line(
        row=row_number, sub_order=sub_order, transaction_id=_text(transaction or ""), payment_date=payment,
        order_date=ordered, dispatch_date=dispatched, status=_text(c[STATUS]), price_type=_text(c[PRICE_TYPE]),
        order_source=_text(c[SOURCE]), sku=_text(c[SKU]), catalog_id=_text(c[CATALOG]), gst_percent=gst,
        quantity=qty, final_settlement=final, fees=fees,
        **{n: named.get(n) for n in NAMED.values()},
        parts={k: str(v.quantize(CENT)) for k, v in parts.items()},
        reasons={COLUMNS[i]: c[i][:TEXT_WIDTH] for i in REASONS if c[i]},
        hold=hold,
    )


def _check_layout(table) -> None:
    width = len(COLUMNS)
    if len(table.rows) < HEADER_ROWS:
        raise Refused("layout_changed")
    if any(len(r) > width and any((x or "").strip() for x in r[width:]) for r in table.rows[:HEADER_ROWS]):
        raise Refused("layout_changed")  # a column added at the end
    groups, names, letters = (tuple(_cells(table, i, width)) for i in range(HEADER_ROWS))
    if (groups, names, letters) != (GROUPS, COLUMNS, LETTERS):
        raise Refused("layout_changed")


def _count_rows(content: bytes, name: str, sheet: str) -> int:
    rows = read_table(content, name, sheet=sheet).rows
    top = HEADER_ROWS if OTHER_SHEETS[sheet] == "letters" else HEADER_ROWS - 1
    data = [r for r in rows[top:] if any((c or "").strip() for c in r)]
    return 0 if len(data) == 1 and (data[0][0] or "").strip() == NO_DATA else len(data)


def parse(content: bytes, file_name: str, *, max_lines: int, max_entries: int, max_inflate_bytes: int) -> Parsed:
    """The payout lines in one Meesho Payments to date file, or Refused. `max_lines` caps the lines read: a bigger file
    is refused, never cut short."""
    workbook, name = _workbook(content, file_name, max_entries, max_inflate_bytes)
    try:
        if tuple(sheet_names(workbook)) != SHEETS:
            raise Refused("layout_changed")
        orders = read_table(workbook, name, sheet=ORDER_SHEET)
        _check_layout(orders)
        other = {s: _count_rows(workbook, name, s) for s in OTHER_SHEETS}
    except FileRejected as exc:
        raise Refused("not_meesho_payments") from exc

    width = len(COLUMNS)
    lines: list[Line] = []
    for index in range(HEADER_ROWS, len(orders.rows)):
        c = _cells(orders, index, width)
        if not any(c):
            continue
        if c[0] == NO_DATA and not any(c[1:]):
            continue  # Meesho's note for a month with no payments
        if len(lines) >= max_lines:
            raise Refused("too_many_lines")
        lines.append(_line(index + 1, c))

    seen: dict[tuple[str, str], list[int]] = {}
    for i, ln in enumerate(lines):
        if ln.hold is None:
            seen.setdefault((ln.sub_order, ln.transaction_id), []).append(i)
    for indexes in seen.values():
        if len(indexes) > 1:  # one sub-order twice in one payment: never merged or picked, both held
            for i in indexes:
                lines[i] = replace(lines[i], hold="same_line_twice")

    dates = [ln.payment_date for ln in lines if ln.payment_date]
    return Parsed(lines=lines, other_counts={k: v for k, v in other.items() if v},
                  period_from=min(dates) if dates else None, period_to=max(dates) if dates else None)

