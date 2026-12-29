"""From a page's visual rows to invoice facts (R1-M6 S1). Pure functions: rows in, facts out.

It anchors on printed labels and on the line table's column headings, never on fixed positions, and says
nothing about a field it cannot place: that field stays blank and is named in `unclear`. What it does not
do: no tax logic, no rate inference, no arithmetic check (R1-M7 does those), no buyer name, address or item
description reaches an own-invoice table (`table.to_table` drops it; purchases use it as the product name to check,
D-108), and no number is parsed through binary float.
The HSN shape is the caller's refdata `hsn.pattern` (format only; the minimum length by turnover is a CA
question this module never decides). Numeric dates are read day first (DD/MM/YYYY); a date that is not a real
calendar date that way is left blank. Two further layouts are read (slice 4c): a tax group over "Rate" and "Amt"
sub-headings (the amount column is used; a rate under IGST is the rate only when there is no GST % column, and a
CGST or SGST rate is never doubled into one), and a row of labels over a row of values (joined into "label: value"
only when every label has a value under it and the row holds nothing else).
One exception to "no arithmetic" (#851): under an item table with no tax columns, a Tally bill's HSN summary gives each
line its HSN's printed rate, and its tax only when the lines add up exactly to the printed summary (`_rates_from_summary`).
A second (#901), for purchase bills only: three tables whose figures run together in one cell are read by `bill_tables`,
and taken only when they add up exactly as printed.
"""

import re
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from .interface import ExtractedInvoice, ExtractedLine, PdfRefused
from .bill_tables import lines_for_bill
from .layout import Cell, Row

GSTIN = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]Z[A-Z0-9]\b")
TOKEN = r"([A-Za-z0-9][A-Za-z0-9/\-]{0,19})"
ORIGINAL = re.compile(r"(?:original|against|ref(?:erence)?)\s*(?:tax\s*)?invoice\s*(?:no|number|num|#)\.?\s*[:\-]?\s*"
                      + TOKEN, re.I)
# The label word ends where it ends: "Number:" with its value on the next row is not "Num" plus "ber" (#890).
NUMBER = re.compile(r"(?:invoice|inv|bill|credit\s*note|debit\s*note|document)\s*(?:no|number|num|#)(?![A-Za-z])\.?\s*[:\-]?\s*"
                    + TOKEN, re.I)
# A number label alone on its row, its value on the row below (Amazon's credit notes, #890).
NUMBER_LABEL = re.compile(r"^(?:invoice|inv|bill|credit\s*note|debit\s*note|document)\s*(?:no|number|num|#)\.?\s*[:\-]?$",
                          re.I)
DATE_TOKENS = (
    (re.compile(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})\b"), "{0}-{1}-{2}", "%d-%m-%Y"),
    (re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"), "{0}-{1}-{2}", "%Y-%m-%d"),
    (re.compile(r"\b(\d{1,2})[ -]([A-Za-z]{3})[a-z]*[ ,-]+(\d{4})\b"), "{0} {1} {2}", "%d %b %Y"),
    # Tally prints "5-Nov-26" (#851): a month name with a two-digit year is not ambiguous, so it is read as 20YY.
    (re.compile(r"\b(\d{1,2})[ -]([A-Za-z]{3})[a-z]*[ -](\d{2})\b"), "{0} {1} {2}", "%d %b %y"),
)
# "Original for recipient" is the copy marker at the top of an invoice, not the buyer's block (#853).
# A date that is not the document's own: the order, the e-invoice acknowledgement, the delivery note, a due date (#851).
# A payment's "Date & Time" is a payment's, not the bill's (#901).
OTHER_DATE = re.compile(r"(?:order|ack(?:nowledge?ment)?|delivery\s*note|dispatch|due|challan|po|lr|e-?way\s*bill|payment"
                        r"|transaction)\.?\s*$",
                        re.I)
# "Buyer's Order No." is a field of the seller's block, not the buyer's heading (#851).
BUYER = re.compile(r"bill(?:ed|ing)?\s*(?:to|address)|buyer(?![\u2019']?s?\s*(?:order|ref))|receiver|consignee|ship(?:ped|ping)?\s*(?:to|address)|customer(?!\s*(?:care|support|service))|(?<!for\s)(?<!for)recipient", re.I)
SELLER = re.compile(r"seller|supplier|sold\s*by", re.I)
TOTAL = re.compile(r"grand\s*total|total\s*amount|invoice\s*total|total\s*invoice\s*value|amount\s*payable|net\s*payable"
                   r"|total\s*payable", re.I)
TABLE_END = re.compile(r"^(grand\s*)?total\b|amount\s*in\s*words|bank|terms|declaration|authori[sz]ed", re.I)
MONEY = re.compile(r"^[₹]?\s*(?:rs\.?\s*)?(-?\d[\d,]*(?:\.\d+)?)$", re.I)
QTY_UNIT = re.compile(r"^(\d[\d,]*(?:\.\d+)?)\s*([A-Za-z]{1,10})?$")
DOC_TYPES = (("credit note", "Credit note"), ("debit note", "Debit note"), ("tax invoice", "Invoice"),
             ("invoice", "Invoice"))
TITLE_ROWS = 6
LONE_TITLE = re.compile(r"(?:(?:commission|fee|service)\s*/\s*)?(?:tax\s+)?invoice|credit\s+note|debit\s+note", re.I)
LABEL_ONLY = re.compile(
    r"^(?:original\s+)?(?:(?:tax\s+)?invoice|credit\s*note|debit\s*note)\s*(?:no|number|date|#)\.?\s*:?$"
    r"|^dated?$|^place\s+of\s+supply$|^gstin$", re.I)
LABEL_WORDS = {"date", "dated"}  # never an invoice number: the label of the cell next to it (#851)
# The supplier's name as Indian bills print it over the signature: "for ACME TRADERS" above "Authorised Signatory".
SIGNED_FOR = re.compile(r"^for\s+([A-Za-z0-9][A-Za-z0-9&.,'()/\- ]{1,98}?)\s*:?$", re.I)
SIGNATORY = re.compile(r"authori[sz]ed\s+signat", re.I)
SIGNATORY_REACH = 4  # rows: the signatory line sits just under the name
COLUMN_SLACK = 30  # float-ok: points; a party heading this far right of a cell still heads its column
SUB_RATE = re.compile(r"^(?:rate(?:\s*%)?|%)$", re.I)
SUB_AMOUNT = re.compile(r"^(?:amt|amount)\.?$", re.I)
SUB_REACH = 40  # float-ok: points; a Rate or Amt cell farther than this from every tax heading is not under one
TAX_COLUMNS = ("igst", "cgst", "sgst", "cess")


def text_of(row: Row) -> str:
    return " ".join(c.text for c in row)


def money(text: str) -> str | None:
    m = MONEY.match(text.strip())
    if not m:
        return None
    clean = m.group(1).replace(",", "")
    try:
        return format(Decimal(clean), "f")
    except InvalidOperation:
        return None


def parse_date(text: str) -> str | None:
    for pattern, fmt_in, fmt in DATE_TOKENS:
        m = pattern.search(text)
        if m:
            try:
                return datetime.strptime(fmt_in.format(*m.groups()), fmt).strftime("%d-%m-%Y")  # noqa: DTZ007
            except ValueError:
                return None
    return None


@dataclass
class PageFacts:
    page: int
    numbers: set[str] = field(default_factory=set)
    original_numbers: set[str] = field(default_factory=set)
    dates: set[str] = field(default_factory=set)
    doc_type: set[str] = field(default_factory=set)
    seller: set[str] = field(default_factory=set)
    buyer: set[str] = field(default_factory=set)
    places: set[str] = field(default_factory=set)
    totals: list[str] = field(default_factory=list)
    lines: list[ExtractedLine] = field(default_factory=list)
    table_found: bool = False
    has_title: bool = False
    gstins: list[str] = field(default_factory=list)  # in print order (#853)
    order_label: bool = False  # "Order Number", "Order No." or "Order ID" is printed (#853)
    sold_by: bool = False  # "Sold by" is printed (#853)
    seller_names: set[str] = field(default_factory=set)


def _overlap(a: Cell, b: Cell) -> float:  # float-ok: page geometry in points, never money
    return min(a.x1, b.x1) - max(a.x0, b.x0)


def join_stacked_labels(rows: list[Row]) -> list[Row]:
    """A row of labels over a row of values becomes one row of "label: value" cells. Only when every cell of the
    first row is a known label and each has its own value cell under it; otherwise both rows are left as they are."""
    out: list[Row] = []
    i = 0
    while i < len(rows):
        row = rows[i]
        nxt = rows[i + 1] if i + 1 < len(rows) else None
        if nxt is not None and all(LABEL_ONLY.match(c.text.strip()) for c in row):
            used: set[int] = set()
            joined: Row = []
            for label in row:
                best = max(((j, _overlap(label, v)) for j, v in enumerate(nxt) if j not in used),
                           key=lambda t: t[1], default=(None, 0))
                if best[0] is None or best[1] <= 0:
                    joined = []
                    break
                used.add(best[0])
                value = nxt[best[0]]
                joined.append(Cell(f"{label.text.strip().rstrip(':')}: {value.text}", min(label.x0, value.x0),
                                   max(label.x1, value.x1)))
            if joined and len(used) == len(row) and len(nxt) == len(row):
                out.append(joined)
                i += 2
                continue
        if all(LABEL_ONLY.match(c.text.strip()) for c in row):
            i += 1  # labels with no value under them carry no fact, and read as text they would invent one
            continue
        if nxt is not None:
            row, rest = _join_some_labels(row, nxt)
            if rest is not nxt:
                out.append(row)
                rows = rows[:i + 1] + [rest] + rows[i + 2:]
                i += 1
                continue
        out.append(row)
        i += 1
    return out


ORDER_LABEL = re.compile(r"\border\s*(number|no\b\.?|id\b)", re.I)
SOLD_BY = re.compile(r"\bsold\s+by\b", re.I)


def _join_some_labels(row: Row, nxt: Row) -> tuple[Row, Row]:
    """A row that mixes labels with other text, such as a letterhead beside "Invoice No." and "Dated" (Tally, #851):
    each label whose own value sits right under it, holding a digit, becomes "label: value", and that value leaves the
    next row. A label with nothing clearly under it is left as it is. Returns the next row itself when nothing joined."""
    joined: Row = []
    taken: set[int] = set()
    for cell in row:
        if LABEL_ONLY.match(cell.text.strip()):
            width = min(cell.x1 - cell.x0, max((v.x1 - v.x0 for v in nxt), default=0))
            under = [(j, _overlap(cell, v)) for j, v in enumerate(nxt) if j not in taken
                     and not LABEL_ONLY.match(v.text.strip()) and any(ch.isdigit() for ch in v.text)]
            best = max(under, key=lambda t: t[1], default=(None, 0))
            if best[0] is not None and width > 0 and best[1] >= width / 2:
                value = nxt[best[0]]
                taken.add(best[0])
                joined.append(Cell(f"{cell.text.strip().rstrip(':')}: {value.text}", min(cell.x0, value.x0),
                                   max(cell.x1, value.x1)))
                continue
        joined.append(cell)
    if not taken:
        return row, nxt
    return joined, [v for j, v in enumerate(nxt) if j not in taken]


def _side(labels: list[tuple[Cell, str]], cell: Cell) -> str:
    """Whose block a cell is in: the party heading over its column. A heading that overlaps the cell wins (the latest
    one); else the nearest heading to its left; with none, the cell is in the letterhead, the seller's (#851). Per
    cell, not per row, so a letterhead beside a "Buyer (Bill to)" column stays the seller's."""
    over = [side for head, side in labels if _overlap(head, cell) > 0]
    if over:
        return over[-1]
    left = [(head.x0, n, side) for n, (head, side) in enumerate(labels) if head.x0 <= cell.x0 + COLUMN_SLACK]
    return max(left)[2] if left else "seller"


def _invoice_date(text: str) -> str | None:
    """The first date in a row that follows the word "date" and is not another document's (order, acknowledgement)."""
    low = text.casefold()
    for m in re.finditer("date", low):
        if OTHER_DATE.search(low[:m.start()]) or "original" in low[:m.start()]:
            continue
        if re.match(r"date\s*(?:&|and)\s*time", low[m.start():]):
            continue  # a time stamp (a payment's), never a bill's own date (#901)
        d = parse_date(text[m.start():])
        if d:
            return d
    return None


def read_page(page: int, rows: list[Row], hsn: re.Pattern, supplier_bill: bool = False) -> PageFacts:
    """`supplier_bill` (#901): a purchase bill, where three more tables are read (`bill_tables`) when the usual one
    gives no lines."""
    f = PageFacts(page)
    rows = join_stacked_labels(rows)
    texts = [text_of(r) for r in rows]
    for t in texts[:TITLE_ROWS]:
        if ":" in t or re.search(r"\btotal\b|amount", t, re.I):
            continue  # "Invoice Date: ..." is a field and "Total Invoice amount" a figure, not the document's title
        low = t.casefold()
        for needle, kind in DOC_TYPES:
            if needle in low:
                f.doc_type.add(kind)
                break
        if "invoice" in low or "credit note" in low or "debit note" in low:
            f.has_title = True
    if not f.doc_type:
        # A title printed under a long letterhead (Flipkart's "Commission/Tax Invoice" and "CREDIT NOTE", #965): a row
        # that is the title alone, above the buyer's block. Only a whole-row title counts this far down the page.
        for t in texts[TITLE_ROWS:]:
            if BUYER.search(t):
                break
            title = LONE_TITLE.fullmatch(t.strip())
            if title:
                f.doc_type.add(next(kind for needle, kind in DOC_TYPES if needle in title.group(0).casefold()))
                f.has_title = True
                break
    labels: list[tuple[Cell, str]] = []  # the party headings seen so far, in page order
    for n, (row, t) in enumerate(zip(rows, texts, strict=True)):
        for cell in row:
            if BUYER.search(cell.text):
                labels.append((cell, "buyer"))
            elif SELLER.search(cell.text):
                labels.append((cell, "seller"))
            for g in GSTIN.findall(cell.text):
                (f.buyer if _side(labels, cell) == "buyer" else f.seller).add(g)
                if g not in f.gstins:
                    f.gstins.append(g)
            signed = SIGNED_FOR.match(cell.text.strip())
            if signed and any(SIGNATORY.search(x) for x in texts[n:n + SIGNATORY_REACH + 1]):
                f.seller_names.add(" ".join(signed.group(1).split()))
        original = ORIGINAL.search(t)
        rest = t
        if original:
            f.original_numbers.add(original.group(1))
            rest = t[:original.start()] + " " + t[original.end():]
        number = NUMBER.search(rest)
        if number and number.group(1).casefold() not in LABEL_WORDS:
            f.numbers.add(number.group(1))
        elif NUMBER_LABEL.match(t.strip()) and n + 1 < len(texts):
            below = re.fullmatch(TOKEN, texts[n + 1].strip())
            if below and below.group(1).casefold() not in LABEL_WORDS and not parse_date(below.group(1)):
                f.numbers.add(below.group(1))
        low = rest.casefold()
        if "date" in low and "due" not in low and not original:
            d = _invoice_date(rest)
            if d:
                f.dates.add(d)
        pos = re.search(r"place\s*of\s*supply\s*[:\-]?\s*(.+)$", t, re.I)
        if pos:
            value = pos.group(1).strip()
            code = re.search(r"\b(\d{2})\b", value)
            f.places.add(code.group(1) if code else re.sub(r"[^A-Za-z &]", "", value).strip()[:40])
        f.order_label = f.order_label or bool(ORDER_LABEL.search(t))
        f.sold_by = f.sold_by or bool(SOLD_BY.search(t))
        rupee_total = re.match(r"^total\s*:?$", row[0].text.strip(), re.I) and row[-1].text.strip().casefold().startswith(("₹", "rs"))
        if TOTAL.search(t) or rupee_total:  # "Total ... ₹ 28,530.00": the bill's total in rupees (Tally, #851)
            nums = [money(c.text) for c in row]
            nums = [n for n in nums if n is not None]
            if nums:
                f.totals.append(nums[-1])
    f.lines, f.table_found = _table(page, rows, hsn)
    if supplier_bill and f.lines and not f.totals:
        # A line table closed by a bare "Total" row of its column sums, the bill's total last (Flipkart's fee invoice,
        # #965): that last sum is the invoice total. Only one such row, only when nothing else printed a total, and only
        # when the row has the total beside at least the value and the tax, and it is the largest of them.
        sums = [[n for n in (money(c.text) for c in row[1:]) if n is not None] for row in rows
                if re.fullmatch(r"total\s*:?", row[0].text.strip(), re.I)]
        if len(sums) == 1 and len(sums[0]) >= 3 and Decimal(sums[0][-1]) == max(map(Decimal, sums[0])):
            f.totals.append(sums[0][-1])
    if supplier_bill and not f.seller and len(f.buyer) > 1:
        # A bill printing its supplier's GSTIN only in the footer, under the buyer's block (Meesho, #905): the GSTIN
        # whose PAN is the one printed as "PAN No." on the bill is the supplier's.
        pans = {m.group(1) for t in texts for m in re.finditer(r"PAN\s*(?:No|Number)?\.?\s*:?\s*([A-Z]{5}\d{4}[A-Z])", t)}
        mine = [g for g in f.buyer if g[2:12] in pans]
        if len(mine) == 1:
            f.buyer.discard(mine[0])
            f.seller.add(mine[0])
    # The usual table read nothing, or lines without a rate (a tax printed on the row above, #905): try the others.
    if supplier_bill and (not f.lines or any(ln.gst_rate is None for ln in f.lines)):
        more, total = lines_for_bill(page, rows, hsn)
        if more:
            f.lines, f.table_found = more, True
        if total is not None and not f.totals:
            f.totals.append(total)
    return f


DESCRIPTION_MAX = 100  # the sandbox's cap on any field read (sandbox.MAX_TEXT)
DESCRIPTION_HEAD = re.compile(r"^(?:description|item|product|particulars|goods|name\s+of\s+(?:goods|product|item))", re.I)
NOT_DESCRIPTION = re.compile(r"\b(?:code|no|sr|sl|id)\b\.?", re.I)


def _is_description(s: str) -> bool:
    return bool(DESCRIPTION_HEAD.match(s)) and not NOT_DESCRIPTION.search(s)


SERIAL_HEAD = re.compile(r"^(?:s|sr|sl)\.?\s*(?:no\.?)?$|^sn\.?$|^#$|^no\.?$", re.I)  # "SN." is Meesho's (#965)

HEADER_KEYS = (
    ("serial", lambda s: bool(SERIAL_HEAD.match(s))),  # a column of its own, so its numbers never join the description
    ("hsn", lambda s: "hsn" in s or "sac" in s or "service accounting code" in s),  # spelt out by Flipkart (#965)
    ("description", _is_description),
    ("quantity", lambda s: s.startswith("qty") or s.startswith("quantity")),
    ("unit", lambda s: s in ("unit", "uom") or s.startswith("unit of")),
    ("taxable_value", lambda s: "taxable" in s and "rate" not in s and "%" not in s),  # "Taxable Rate" is a rate
    ("gst_rate", lambda s: ("gst" in s or s.startswith("tax")) and ("%" in s or "rate" in s) and "amt" not in s
     and not any(t in s for t in ("igst", "cgst", "sgst", "utgst"))),
    ("igst", lambda s: s.startswith("igst") and "%" not in s and "rate" not in s),
    ("cgst", lambda s: s.startswith("cgst") and "%" not in s and "rate" not in s),
    ("sgst", lambda s: (s.startswith("sgst") or s.startswith("utgst")) and "%" not in s and "rate" not in s),
    ("cess", lambda s: s.startswith("cess") and "%" not in s and "rate" not in s),
)


AMOUNT_HEAD = re.compile(r"^(?:amount|amt)\.?(?:\s*\((?:rs\.?|inr|₹)\))?$", re.I)


def _columns(row: Row, need: tuple[str, ...] = ("hsn", "taxable_value")) -> dict[str, Cell] | None:
    """The table's headings, or None when a column in `need` is missing (an HSN and a taxable value column for the line
    table). When the line table has no tax columns at all (the tax is added under it, as Tally prints it), its "Amount" column is the value before
    tax (#851). With any tax column in the lines, "Amount" may include the tax, so it is never used then."""
    cols: dict[str, Cell] = {}
    amount: Cell | None = None
    others: list[Cell] = []
    for cell in row:
        s = " ".join(cell.text.casefold().split())
        if AMOUNT_HEAD.match(s):
            amount = amount or cell
            others.append(cell)
            continue
        if not any(test(s) for _, test in HEADER_KEYS):
            others.append(cell)
            continue
        for name, test in HEADER_KEYS:
            if test(s):
                if name in ("description", "serial") and name in cols:
                    break  # "Item" and "Description" both: the first is kept; a second never spoils the table
                if name in cols:
                    return None  # the same heading twice: not a table we can read
                cols[name] = cell
                break
    if "taxable_value" not in cols and amount is not None and "description" in cols \
            and not any(t in cols for t in (*TAX_COLUMNS, "gst_rate")):
        cols["taxable_value"] = amount
        cols["_amount_is_value"] = amount  # a marker, never a column of its own (see _line)
    # An IGST-only table names its rate "IGST Rate (%)" (Flipkart's fee invoices, #965): with no CGST or SGST column, the
    # IGST rate is the line's GST rate. Beside CGST and SGST columns a head's rate is half of it, so it is never taken then.
    if "gst_rate" not in cols and not any(t in cols for t in ("cgst", "sgst")):
        igst_rate = [c for c in others if re.match(r"^igst\s*(?:rate|%)", " ".join(c.text.casefold().split()))]
        if len(igst_rate) == 1:
            cols["gst_rate"] = igst_rate[0]
            others.remove(igst_rate[0])
    if not all(n in cols for n in need):
        return None
    # The other headings (Rate, MRP, Discount, ...) are kept as columns read into nothing, so a value under one of them
    # is never taken for the next column's (#851: a "Total Discount" read as the taxable value).
    for n, cell in enumerate(others):
        if cell is not cols.get("taxable_value"):
            cols[f"_other{n}"] = cell
    return cols



STACK_MAX = 3  # heading rows printed one under another ("Taxable" over "Value") that are read as one heading row


def _heading_only(row: Row, hsn: re.Pattern) -> bool:
    """Every cell is a short word heading: no amount, no HSN code. A unit alone ("(%)", under "IGST Rate") counts (#965)."""
    return all(money(c.text) is None and not hsn.fullmatch(c.text.strip()) and re.search(r"[A-Za-z%₹]", c.text)
               and len(c.text) <= 30 for c in row)


def _stacked(rows: list[Row]) -> Row:
    """Heading rows printed one under another, joined column by column: cells that overlap across the rows become one
    heading, read top to bottom ("Taxable" over "Value" is "Taxable Value")."""
    groups: list[list[Cell]] = []
    for row in rows:
        for cell in row:
            for group in groups:
                if any(_overlap(cell, other) > 0 for other in group):
                    group.append(cell)
                    break
            else:
                groups.append([cell])
    return sorted((Cell(" ".join(c.text for c in g), min(c.x0 for c in g), max(c.x1 for c in g)) for g in groups),
                  key=lambda c: c.x0)


def _heading(rows: list[Row], i: int, hsn: re.Pattern, need: tuple[str, ...]) -> tuple[dict[str, Cell] | None, int]:
    """(columns, how many rows the heading takes) for a heading starting at row i: one row, or up to STACK_MAX heading
    rows read together when no single row is a heading."""
    cols = _columns(rows[i], need)
    if cols is not None or not _heading_only(rows[i], hsn):
        return cols, 1
    for k in range(2, STACK_MAX + 1):
        block = rows[i:i + k]
        if len(block) < k or not _heading_only(block[-1], hsn) or _columns(block[-1], need) is not None:
            break  # a row that is a heading on its own starts its own table; it is never joined to the text above
        cols = _columns(_stacked(block), need)
        if cols is not None:
            return cols, k
    return None, 1


def _table(page: int, rows: list[Row], hsn: re.Pattern) -> tuple[list[ExtractedLine], bool]:
    for i in range(len(rows)):
        cols, width = _heading(rows, i, hsn, ("hsn", "taxable_value"))
        if cols is None:
            continue
        lines = []
        start = i + width
        if start < len(rows) and _split_tax_headings(cols, rows[start]):
            start += 1
        body = rows[start:]
        pending: str | None = None  # a description printed above its own line, which has none on its row (#965)
        for n, data in enumerate(body):
            if TABLE_END.search(data[0].text):
                break
            line = _line(page, data, cols, hsn)
            if line is not None:
                if pending and line.description is None:
                    line = replace(line, description=_description(pending))
                pending = None
                lines.append(line)
                continue
            more = _wrapped_description(data, cols)
            if not more:
                continue
            after = _line(page, body[n + 1], cols, hsn) if n + 1 < len(body) else None
            # A table with no serial column centres a long description on its line, half above it (Flipkart, #965): a
            # description row right over a line with none is that line's. With a serial column the description starts on
            # the serial's row (Meesho prints "2 OTHER CHARGES" under its amounts), so the row stays the last line's.
            if "serial" not in cols and after is not None and after.description is None:
                pending = f"{pending} {more}" if pending else more
            elif lines and lines[-1].description is not None:
                lines[-1] = replace(lines[-1], description=_description(f"{lines[-1].description} {more}"))
        if "_amount_is_value" in cols:
            lines = _rates_from_summary(_join_batch_rows(lines), _hsn_summary(rows[start:], hsn))
        if lines and "quantity" not in cols:
            lines = _with_item_quantities(lines, rows[:i], hsn)
        return lines, True
    return [], False


def _join_batch_rows(lines: list[ExtractedLine]) -> list[ExtractedLine]:
    """Tally prints one item over several rows when it comes in more than one batch or with free pieces: the first row
    carries the value, the next rows only a quantity (#851: "1 PCS 18,686.44" then "1 PCS" of the same item). Such a row
    of the same item, HSN and unit, with no value of its own, adds its quantity to the row above; the value stays the
    printed one. Anything else is left as two lines."""
    out: list[ExtractedLine] = []
    for ln in lines:
        prev = out[-1] if out else None
        if (prev is not None and ln.taxable_value is None and prev.taxable_value is not None and ln.description
                and ln.description == prev.description and ln.hsn == prev.hsn and ln.unit == prev.unit
                and ln.quantity is not None and prev.quantity is not None):
            out[-1] = replace(prev, quantity=format(Decimal(prev.quantity) + Decimal(ln.quantity), "f"))
            continue
        out.append(ln)
    return out


PERCENT = re.compile(r"^(\d{1,2}(?:\.\d{1,2})?)\s*%$")
PAISE = Decimal("0.01")


def _hsn_summary(rows: list[Row], hsn: re.Pattern) -> dict[str, tuple[str, Decimal, list[Decimal], list[Decimal]]]:
    """The HSN summary printed under a Tally item table (#851): per HSN, "igst" or "cgst_sgst", the taxable value, the
    rates and the tax amounts, exactly as printed. Rows that do not have that shape are skipped; nothing is guessed."""
    out: dict[str, tuple[str, Decimal, list[Decimal], list[Decimal]]] = {}
    kind = None
    for row in rows:
        low = text_of(row).casefold()
        if kind is None:
            if ("hsn" in low or "sac" in low) and "taxable" in low:
                kind = "igst" if "igst" in low else "cgst_sgst" if "cgst" in low else None
            continue
        code = row[0].text.strip()
        if not hsn.fullmatch(code):
            continue
        rates = [Decimal(m.group(1)) for c in row[1:] if (m := PERCENT.match(c.text.strip()))]
        amounts = [Decimal(v) for c in row[1:] if not PERCENT.match(c.text.strip()) and (v := money(c.text)) is not None]
        need = 1 if kind == "igst" else 2
        if len(rates) == need and len(amounts) >= need + 1 and code not in out:
            out[code] = (kind, amounts[0], rates, amounts[1:need + 1])
    return out


def _rates_from_summary(lines: list[ExtractedLine], summary: dict) -> list[ExtractedLine]:
    """A Tally bill prints tax per HSN under the items, not per line (#851). Each line takes its HSN's rate from that
    summary: the IGST rate, or CGST plus SGST when the two printed rates are equal (the State and Central halves). The
    line's tax is its taxable value times the half-rate (or the IGST rate), to the paise, and is kept only when the
    lines of that HSN add up exactly to the printed taxable value and tax amounts; otherwise the amounts stay blank and
    marked to check. Every number used is one printed on the bill."""
    out = list(lines)
    for code, (kind, taxable, rates, amounts) in summary.items():
        if kind == "cgst_sgst" and rates[0] != rates[1]:
            continue
        rate = rates[0] if kind == "igst" else rates[0] + rates[1]
        idx = [i for i, ln in enumerate(out) if ln.hsn == code]
        valued = [i for i in idx if out[i].taxable_value is not None]
        each = {i: (Decimal(out[i].taxable_value) * rates[0] / 100).quantize(PAISE, rounding=ROUND_HALF_UP)
                for i in valued}
        agrees = bool(valued) and sum(Decimal(out[i].taxable_value) for i in valued) == taxable \
            and all(sum(each.values()) == a for a in amounts)
        for i in idx:
            ln = out[i]
            fields: dict[str, str | None] = {"gst_rate": format(rate.normalize(), "f")}
            unclear = set(ln.unclear) - {"gst_rate"}
            if agrees and i in each:
                tax = format(each[i], "f")
                fields.update({"igst": tax} if kind == "igst" else {"cgst": tax, "sgst": tax})
            elif ln.taxable_value is not None:
                unclear |= {"igst"} if kind == "igst" else {"cgst", "sgst"}
            out[i] = replace(ln, **fields, unclear=frozenset(unclear))
    return out


def _item_quantities(rows: list[Row], hsn: re.Pattern) -> tuple[dict[str, Decimal], dict[str, Decimal] | None] | None:
    """The quantity per HSN from an item table that has HSN and quantity columns but no taxable value (its values are
    in an HSN summary below it). None when there is no such table or one of its lines has no readable quantity. With
    it, each HSN's amount (the last cell of its item rows, #864), or None when any item row ends in no amount."""
    for j in range(len(rows)):
        cols, width = _heading(rows, j, hsn, ("hsn", "quantity"))
        if cols is None or "taxable_value" in cols:
            continue
        found: dict[str, Decimal] = {}
        amounts: dict[str, Decimal] | None = {}
        for data in rows[j + width:]:
            if TABLE_END.search(data[0].text):
                break
            got: dict[str, list[str]] = {}
            for cell in data:
                name = _column_for(cell, cols)
                if name:
                    got.setdefault(name, []).append(cell.text)
            code = " ".join(got.get("hsn", []))
            if not hsn.fullmatch(code):
                continue  # a wrapped description
            q = QTY_UNIT.match(" ".join(got.get("quantity", [])).strip())
            if not q:
                return None
            found[code] = found.get(code, Decimal(0)) + Decimal(q.group(1).replace(",", ""))
            amount = money(data[-1].text) if len(data) > 1 else None
            if amounts is not None and amount is not None:
                amounts[code] = amounts.get(code, Decimal(0)) + Decimal(amount)
            else:
                amounts = None
        return (found, amounts) if found else None
    return None


def _with_item_quantities(lines: list[ExtractedLine], above: list[Row], hsn: re.Pattern) -> list[ExtractedLine]:
    """Lines read from an HSN summary (one per HSN and rate) take their quantity from the item table above it: the sum of
    that HSN's item quantities. Only when the two tables name the same HSN codes and each code has one summary line;
    otherwise the quantity stays unclear rather than being split by guess."""
    items = _item_quantities(above, hsn)
    codes = [ln.hsn for ln in lines]
    if items is None or None in codes or len(set(codes)) != len(codes) or set(codes) != set(items[0]):
        return lines
    quantities, amounts = items
    return [replace(ln, quantity=format(quantities[ln.hsn], "f"), unclear=ln.unclear - {"quantity"},
                    item_amount=format(amounts[ln.hsn], "f") if amounts else None) for ln in lines]


def _parent(cell: Cell, cols: dict[str, Cell]) -> str | None:
    """The tax heading a sub-heading sits under: the one it overlaps most, else the one whose centre is nearest."""
    taxes = {n: cols[n] for n in TAX_COLUMNS if n in cols}
    if not taxes:
        return None
    name, head = max(taxes.items(), key=lambda kv: _overlap(cell, kv[1]))
    if _overlap(cell, head) > 0:
        return name
    centre = (cell.x0 + cell.x1) / 2
    name, head = min(taxes.items(), key=lambda kv: abs((kv[1].x0 + kv[1].x1) / 2 - centre))
    return name if abs((head.x0 + head.x1) / 2 - centre) < SUB_REACH else None


def _split_tax_headings(cols: dict[str, Cell], sub: Row) -> bool:
    """The row under the headings holds only "Rate" and "Amt" cells, each under a tax heading: use the amount cell as
    that tax's column and keep the rate cell out of the way. Returns True when the row was such a sub-heading row."""
    kinds = []
    for cell in sub:
        text = cell.text.strip()
        kind = "rate" if SUB_RATE.match(text) else "amount" if SUB_AMOUNT.match(text) else None
        parent = _parent(cell, cols)
        if kind is None or parent is None:
            return False
        kinds.append((kind, parent, cell))
    for kind, parent, cell in kinds:
        if kind == "amount":
            cols[parent] = cell
        elif parent == "igst" and "gst_rate" not in cols:
            cols["gst_rate"] = cell
        else:
            cols[f"{parent}_rate"] = cell
    return bool(kinds)


def _column_for(cell: Cell, cols: dict[str, Cell]) -> str | None:
    cols = {k: v for k, v in cols.items() if k != "_amount_is_value"}
    best, best_overlap = None, 0.0  # float-ok: page geometry in points, never money
    for name, head in cols.items():
        overlap = min(cell.x1, head.x1) - max(cell.x0, head.x0)
        if overlap > best_overlap:
            best, best_overlap = name, overlap
    if best is None:
        centre = (cell.x0 + cell.x1) / 2
        name, head = min(cols.items(), key=lambda kv: abs((kv[1].x0 + kv[1].x1) / 2 - centre))
        best = name if abs((head.x0 + head.x1) / 2 - centre) < 40 else None
    return None if best is None or best.startswith("_other") else best


def _description(text: str) -> str | None:
    """Spaces folded; over the cap it is cut at the last whole word that fits (the business checks it anyway)."""
    text = " ".join(text.split())
    if len(text) > DESCRIPTION_MAX:
        cut = text[:DESCRIPTION_MAX + 1].rsplit(" ", 1)[0]
        text = cut if 0 < len(cut) <= DESCRIPTION_MAX else text[:DESCRIPTION_MAX]
    return text or None


def _data_column(cell: Cell, cols: dict[str, Cell]) -> str | None:
    """`_column_for`, except that text starting in the serial column is the item's (#851): a line number printed against
    the item ("1MP BIOPLASTICA"), or a wrapped item line indented under it. A serial number has no letters."""
    name = _column_for(cell, cols)
    if name == "serial" and "description" in cols and re.search(r"[A-Za-z]{2}", cell.text):
        return "description"
    return name


def cells_x0(data: Row, got: dict[str, list[str]]) -> float:  # float-ok: page geometry
    """Where the first description cell of a line starts."""
    first = got["description"][0]
    return next((c.x0 for c in data if c.text == first), 0.0)  # float-ok: page geometry in points


def _without_serial(text: str, x0: float, serial: Cell) -> str:  # float-ok: x0 is page geometry
    """A line number printed against the item ("1MP BIOPLASTICA", #851): the cell starts in the serial column, so its
    leading digits are the line's number, not the item's name."""
    if serial.x0 - COLUMN_SLACK / 3 <= x0 <= serial.x1:
        m = re.match(r"^\d{1,3}\.?\s*(?=\S)", text)
        if m and re.search(r"[A-Za-z]", text[m.end():]):
            return text[m.end():]
    return text


def _wrapped_description(data: Row, cols: dict[str, Cell]) -> str | None:
    """A row whose every cell sits under the description heading is the line above's description, wrapped."""
    if "description" not in cols or any(_data_column(c, cols) != "description" for c in data):
        return None
    return " ".join(c.text for c in data)


def _line(page: int, data: Row, cols: dict[str, Cell], hsn: re.Pattern) -> ExtractedLine | None:
    got: dict[str, list[str]] = {}
    for cell in data:
        name = _data_column(cell, cols)
        if name:
            got.setdefault(name, []).append(cell.text)
    hsn_text = " ".join(got.get("hsn", []))
    taxable = money(" ".join(got.get("taxable_value", []))) if "taxable_value" in got else None
    if not hsn.fullmatch(hsn_text) and taxable is None:
        return None  # a wrapped description or a sub-heading, not a line
    if not hsn.fullmatch(hsn_text) and not got.get("description") and not got.get("quantity"):
        return None  # a value alone: a sub-total, a tax or a round-off row under the table, not an item (#851)
    if "serial" in cols and got.get("description"):
        got["description"][0] = _without_serial(got["description"][0], cells_x0(data, got), cols["serial"])
    unclear: set[str] = set()
    values: dict[str, str | None] = {"hsn": hsn_text if hsn.fullmatch(hsn_text) else None, "taxable_value": taxable}
    quantity = unit = None
    quantities = got.get("quantity", [])
    if len(quantities) > 1 and all(QTY_UNIT.match(x.strip()) for x in quantities):
        quantities = quantities[-1:]  # "Shipped" and "Billed" (Tally): the billed quantity is the last (#851)
    q = QTY_UNIT.match(" ".join(quantities).strip())
    if q:
        quantity = q.group(1).replace(",", "")
        unit = q.group(2)
    if "unit" in got and got["unit"]:
        unit = " ".join(got["unit"]).strip() or unit
    values.update(quantity=quantity, unit=unit)
    values["description"] = _description(" ".join(got.get("description", []))) if "description" in got else None
    rate = " ".join(got.get("gst_rate", [])).replace("%", "").strip()
    values["gst_rate"] = money(rate) if rate else None
    for name in ("igst", "cgst", "sgst", "cess"):
        text = " ".join(got.get(name, [])).strip()
        values[name] = money(text) if text and text != "-" else None  # a blank or dash column is "not charged"
    for name in ("hsn", "quantity", "taxable_value", "gst_rate"):
        if values[name] is None:
            unclear.add(name)
    if unit is None and "unit" in cols:
        unclear.add("unit")  # a unit column we could not read; a layout with no unit column prints none (not unclear)
    return ExtractedLine(page=page, unclear=frozenset(unclear), **values)


def one(values: set[str]) -> str | None:
    return next(iter(values)) if len(values) == 1 else None


def assemble(pages: list[PageFacts], max_documents: int, repeated_title_ok: bool = False) -> list[ExtractedInvoice]:
    """Pages to documents. A page naming a different document number starts a new document; a page with no
    number continues the document before it only when it carries no title or date of its own. Anything else is
    an ambiguous boundary and the whole PDF is refused: a boundary is never guessed.

    `repeated_title_ok` (a supplier's bill, #851): a page with no number that only repeats the title ("Tax Invoice",
    page 2 of an Amazon bill) continues the bill, as long as any date on it is one the bill already has."""
    docs: list[list[PageFacts]] = []
    for f in pages:
        if len(f.numbers) > 1:
            raise PdfRefused("ambiguous_split")
        number = one(f.numbers)
        current = docs[-1] if docs else None
        if current is None:
            docs.append([f])
        elif number is None:
            known = set().union(*(g.dates for g in current))
            if repeated_title_ok and f.dates <= known:
                current.append(f)
                continue
            if f.has_title or f.dates:
                raise PdfRefused("ambiguous_split")
            current.append(f)
        elif number == one(current[0].numbers):
            current.append(f)
        else:
            docs.append([f])
        if len(docs) > max_documents:
            raise PdfRefused("too_many_documents")
    return [_invoice(d) for d in docs]


def _agree(sets: list[set[str]]) -> str | None:
    union = set().union(*sets)
    return one(union)


def _invoice(group: list[PageFacts]) -> ExtractedInvoice:
    unclear: set[str] = set()

    def pick(name: str, sets: list[set[str]]) -> str | None:
        value = _agree(sets)
        if value is None:
            unclear.add(name)
        return value

    kinds = set().union(*(f.doc_type for f in group))
    kind = one(kinds) if len(kinds) == 1 else None
    if kind is None:
        unclear.add("doc_type")
    totals = [t for f in group for t in f.totals]
    originals = set().union(*(f.original_numbers for f in group))
    if kind in ("Credit note", "Debit note") and len(originals) != 1:
        unclear.add("original_number")
    lines = tuple(line for f in group for line in f.lines)
    if not lines:
        unclear.add("lines")
    return ExtractedInvoice(
        pages=tuple(f.page for f in group),
        seller_gstin=pick("seller_gstin", [f.seller for f in group]),
        seller_name=_agree([f.seller_names for f in group]),  # a purchase bill's supplier (#851); never staged
        doc_type=kind,
        doc_number=pick("doc_number", [f.numbers for f in group]),
        doc_date=pick("doc_date", [f.dates for f in group]),
        original_number=one(originals) if len(originals) == 1 else None,
        buyer_gstin=_agree([f.buyer for f in group]),  # a B2C invoice has none: blank is not unclear
        place_of_supply=pick("place_of_supply", [f.places for f in group]),
        invoice_total=totals[-1] if totals else None,
        lines=lines,
        unclear=frozenset(unclear),
        gstins=",".join(dict.fromkeys(g for f in group for g in f.gstins)) or None,
        buyer_gstins=",".join(sorted(set().union(*(f.buyer for f in group)))) or None,
        kind_hint="marketplace_order" if any(f.order_label for f in group) and any(f.sold_by for f in group) else None,
    )
