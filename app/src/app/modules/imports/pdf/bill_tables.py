"""Three more supplier-bill tables the text reader reads (#901), for purchase bills only.

Each is found by its printed headings, never by fixed positions, and its figures are taken only when they add up
exactly as printed. These tables print figures so close together that one cell can hold several of them
("₹13,219.509%", "1,438.199%129.449%129.44"). They are split only where the printed form allows: a rupee amount
always has two decimals, and a rate ends in "%". A table that does not add up gives no lines at all, never some of
them, so the bill is typed in or read by AI instead. No figure is ever guessed:

- price and tax blocks: one item over several rows, under "Unit Price, Qty, Net Amount, Tax Rate, Tax Type, Tax
  Amount, Total Amount" (marketplace tax invoices). Taken when net amount plus taxes equals the item's total, and the
  items add up to the printed TOTAL.
- fee subtotals: a service fee invoice or credit note that prints "Subtotal of fees amount", one "Subtotal for" each
  tax, and "Total Invoice amount". Read as one line, taken when fees plus taxes equal the total.
- tax column items: a fee invoice whose item rows put each tax's amount on the row above the item and its rate on the
  row below, under "Taxable Value", SGST, CGST, IGST and Total headings, with a "Total (Rs.)" row (Meesho's monthly fee
  invoice). An item is taken when its taxable value plus taxes is its total, and the items must make the printed total.
- taxable rows: one row per item with the taxable amount, then each tax's rate and amount, then the row's total, all
  under a "Taxable" heading (Tally bills with scheme discounts). A row is taken when each tax is its rate of the taxable
  amount and the row adds up to its total.
"""

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from .interface import ExtractedLine
from .layout import Cell, Row, cut

PAISE = Decimal("0.01")
HUNDRED = Decimal(100)
TAX_NAME = re.compile(r"^(IGST|CGST|SGST|UTGST|CESS)$", re.I)
TAX_HEAD = re.compile(r"^(IGST|CGST|SGST|UTGST|CESS)(?:/(?:SGST|UTGST))?$", re.I)  # "SGST/UTGST" is one column
_FIELD = {"igst": "igst", "cgst": "cgst", "sgst": "sgst", "utgst": "sgst", "cess": "cess"}
DESCRIPTION_MAX = 100
TAX_COLUMNS = ("igst", "cgst", "sgst", "cess")
COLUMN_REACH = 30  # points: a figure this far from a heading's centre is not under it


def _text(row: Row) -> str:
    return " ".join(c.text for c in row)


def _dec(s: str) -> Decimal | None:
    try:
        return Decimal(s.replace(",", "").replace("₹", "").replace(" ", ""))
    except InvalidOperation:
        return None


def _s(d: Decimal) -> str:
    return format(d, "f")


def _description(text: str) -> str | None:
    text = " ".join(text.split())
    if len(text) > DESCRIPTION_MAX:
        cut_at = text[:DESCRIPTION_MAX + 1].rsplit(" ", 1)[0]
        text = cut_at if 0 < len(cut_at) <= DESCRIPTION_MAX else text[:DESCRIPTION_MAX]
    return text or None


def _rate_total(rates: dict[str, Decimal]) -> str | None:
    """The GST rate of a line: IGST alone, or CGST plus SGST (cess is not part of it)."""
    gst = [r for name, r in rates.items() if name != "cess"]
    return _s(sum(gst, Decimal(0))) if gst else None


def lines_for_bill(page: int, rows: list[Row], hsn: re.Pattern) -> tuple[list[ExtractedLine], str | None]:
    """The lines of one page of a supplier bill in one of these tables, and the bill's total when the table prints it."""
    for reader in (_price_tax_blocks, _fee_subtotals, _taxable_rows, _tax_column_items):
        got = reader(page, rows, hsn)
        if got is not None:
            return got
    return [], None


# --- price and tax blocks ---------------------------------------------------------------------------------------

RUPEES = r"₹\s?-?[\d,]*\d\.\d{2}"
BLOCK_TOKEN = re.compile(RUPEES + r"|\d{1,2}(?:\.\d{1,2})?%|\b(?:IGST|CGST|SGST|UTGST|CESS)\b|\d+(?:\.\d+)?", re.I)
SERIAL = re.compile(r"^(\d{1,3})(?=\D|$)")


def _block_heading(rows: list[Row]) -> tuple[int, Cell, Cell] | None:
    for i, row in enumerate(rows):
        t = _text(row)
        if not (re.match(r"^s(?:l|r|i)\.?(?:\s|$)", row[0].text, re.I) and re.search(r"\bnet\b", t, re.I)
                and re.search(r"\btotal\b", t, re.I) and re.search(r"\btax\b", t, re.I)):
            continue
        near = [c for r in rows[i:i + 3] for c in r]
        desc = next((c for c in near if c.text.casefold().startswith("description")), None)
        unit = [c for c in near if c.text.casefold().startswith("unit")]
        if desc and unit:
            return i, desc, min(unit, key=lambda c: c.x0)
    return None


def _price_tax_blocks(page: int, rows: list[Row], hsn: re.Pattern):
    found = _block_heading(rows)
    if found is None:
        return None
    i, desc_head, unit_head = found
    edge = unit_head.x0 - 2
    blocks: list[list[Row]] = []
    printed_total = None
    for row in rows[i + 1:]:
        first = row[0]
        if re.match(r"^total\b", first.text, re.I):
            amounts = re.findall(RUPEES, _text(row))
            printed_total = _dec(amounts[-1]) if amounts else None
            break
        if first.x0 < desc_head.x0 and SERIAL.match(first.text):
            blocks.append([row])
        elif blocks:
            blocks[-1].append(row)
    if not blocks:
        return None
    lines, totals = [], []
    for block in blocks:
        got = _block_line(page, block, edge, hsn)
        if got is None:
            return [], None  # one item that doesn't add up: no lines from this table, never some of them
        lines.append(got[0])
        totals.append(got[1])
    if printed_total is None or sum(totals, Decimal(0)) != abs(printed_total):
        return [], None
    return lines, _s(abs(printed_total))


def _block_line(page: int, block: list[Row], edge: float, hsn: re.Pattern):  # float-ok: page geometry
    left = " ".join(c.text for r in block for c in r if c.x1 <= edge + 4)
    right = " ".join(c.text for r in block for c in r if c.x1 > edge + 4)
    tokens = [m.group(0) for m in BLOCK_TOKEN.finditer(right)]
    money = [(n, _dec(t)) for n, t in enumerate(tokens) if t.startswith("₹")]
    rates = [_dec(t[:-1]) for t in tokens if t.endswith("%")]
    names = [t.casefold() for t in tokens if TAX_NAME.match(t)]
    if len(money) < 4 or any(v is None for _, v in money) or len(rates) != len(names) or not names:
        return None
    unit_price, net = money[0][1], money[1][1]
    rest = [v for _, v in money[2:]]
    totals = [k for k, t in enumerate(rest) if net + sum(rest, Decimal(0)) - t == t]
    if len(totals) != 1:
        return None
    taxes = [t for k, t in enumerate(rest) if k != totals[0]]
    if len(taxes) != len(names) or len(set(names)) != len(names):
        return None
    after = money[0][0] + 1
    quantity = None
    if after < len(tokens) and re.fullmatch(r"\d+(?:\.\d+)?", tokens[after]):
        q = Decimal(tokens[after])
        if (unit_price * q).quantize(PAISE, ROUND_HALF_UP) == net:
            quantity = _s(q)
    values: dict[str, str | None] = {"igst": None, "cgst": None, "sgst": None, "cess": None}
    per: dict[str, Decimal] = {}
    for name, tax, rate in zip(names, taxes, rates, strict=True):
        values[_FIELD[name]] = _s(tax)
        per[_FIELD[name]] = rate
    code = re.search(r"HSN\s*:?\s*(\d{4,8})", left)
    hsn_text = code.group(1) if code and hsn.fullmatch(code.group(1)) else None
    name_text = re.sub(r"HSN\s*:?\s*\d+", " ", left)
    name_text = SERIAL.sub("", name_text.strip(), count=1).split(" | ")[0].split("|")[0]
    unclear = {k for k, v in (("hsn", hsn_text), ("quantity", quantity)) if v is None}
    line = ExtractedLine(page=page, description=_description(name_text), hsn=hsn_text, quantity=quantity,
                         taxable_value=_s(net), gst_rate=_rate_total(per), unclear=frozenset(unclear), **values)
    return line, net + sum(taxes, Decimal(0))


# --- fee subtotals ----------------------------------------------------------------------------------------------

INR = re.compile(r"(-?)\s*INR\s*(-?[\d,]*\d\.\d{2})", re.I)
SAC = re.compile(r"^99\d{4}$")


def _inr(text: str) -> Decimal | None:
    m = INR.search(text)
    return _dec(m.group(2).lstrip("-")) if m else None


def _fee_subtotals(page: int, rows: list[Row], hsn: re.Pattern):
    fees = total = None
    taxes: dict[str, Decimal] = {}
    for row in rows:
        t = _text(row)
        if re.match(r"^subtotal\s+of\s+fees\s+amount", t, re.I):
            fees = _inr(t)
        elif m := re.match(r"^subtotal\s+for\s+(IGST|CGST|SGST|UTGST|CESS)\b", t, re.I):
            field = _FIELD[m.group(1).casefold()]
            if field in taxes:
                return [], None
            taxes[field] = _inr(t)
        elif re.match(r"^total\s+invoice\s+amount", t, re.I):
            total = _inr(t)
    if fees is None and total is None:
        return None
    if fees is None or total is None or not taxes or any(v is None for v in taxes.values()):
        return [], None
    if fees + sum(taxes.values(), Decimal(0)) != total:
        return [], None
    rates: dict[str, set[Decimal]] = {}
    codes, names = set(), []
    for row in rows:
        texts = [c.text for c in row]
        kind = next((x for x in texts if TAX_NAME.match(x)), None)
        pct = next((x for x in texts if re.fullmatch(r"\d{1,2}(?:\.\d{1,2})?%", x)), None)
        if kind and pct:
            rates.setdefault(_FIELD[kind.casefold()], set()).add(Decimal(pct[:-1]))
        for n, x in enumerate(texts):
            if SAC.match(x):
                codes.add(x)
                follow = texts[n + 1] if n + 1 < len(texts) else ""
                if re.search(r"[A-Za-z]{3}", follow) and not INR.search(follow):
                    names.append(follow)
    per = {k: next(iter(v)) for k, v in rates.items() if len(v) == 1}
    rate = _rate_total(per) if set(per) == set(taxes) else None
    code = next(iter(codes)) if len(codes) == 1 and hsn.fullmatch(next(iter(codes))) else None
    distinct = list(dict.fromkeys(names))
    values = {k: _s(v) for k, v in taxes.items()}
    unclear = {k for k, v in (("hsn", code), ("gst_rate", rate)) if v is None}
    line = ExtractedLine(page=page, description=_description("; ".join(distinct)) if distinct else None, hsn=code,
                         quantity=None, taxable_value=_s(fees), gst_rate=rate, unclear=frozenset(unclear), **values)
    return [line], _s(total)


# --- taxable rows -----------------------------------------------------------------------------------------------

ROW_TOKEN = re.compile(r"\d{1,2}(?:\.\d{1,2})?\s?%|-?[\d,]*\d\.\d{2}")
QTY_HEAD = re.compile(r"^(?:qty|quantity|pcs|nos)\.?$", re.I)


def _taxable_heading(rows: list[Row]):
    for i, row in enumerate(rows):
        heads = {c.text.casefold(): c for c in row}
        desc = next((c for c in row if c.text.casefold().startswith("description")), None)
        code = next((c for c in row if re.match(r"^hsn", c.text, re.I)), None)
        taxable = next((c for c in row if c.text.casefold().startswith("taxable")), None)
        names = [TAX_HEAD.match(c.text).group(1).casefold() for c in sorted(row, key=lambda c: c.x0)
                 if TAX_HEAD.match(c.text) and taxable and c.x0 > taxable.x0]
        if desc and code and taxable and names and "net" not in heads and len(set(names)) == len(names):
            return i, row, desc, code, taxable, names
    return None


def _taxable_rows(page: int, rows: list[Row], hsn: re.Pattern):
    found = _taxable_heading(rows)
    if found is None:
        return None
    i, heading, desc, code_head, taxable_head, names = found
    ordered = sorted(heading, key=lambda c: c.x0)
    after_code = next((c.x0 for c in ordered if c.x0 > code_head.x1), None)
    qty_head = next((c for c in ordered if QTY_HEAD.match(c.text)), None)
    qty_end = next((c.x0 for c in ordered if qty_head and c.x0 > qty_head.x1), None)
    lines: list[ExtractedLine] = []
    printed_total = None
    for row in rows[i + 1:]:
        first = row[0]
        if re.match(r"^total\b", first.text, re.I):
            # the last figure of the row, even when the cell runs several together ("0.0024121.3050,136.00")
            figures = re.findall(r"[\d,]*\d\.\d{2}", row[-1].text) if len(row) > 1 else []
            printed_total = _s(_dec(figures[-1])) if figures and row[-1].text.endswith(figures[-1]) else None
            break
        item = re.match(r"^(\d{1,3})\s*(?=[A-Za-z])(.+)$", first.text)
        if not item or first.x0 > desc.x0:
            continue
        right = " ".join(c.text for c in row if c.x0 >= taxable_head.x0 - 10)
        tokens = [m.group(0).replace(" ", "") for m in ROW_TOKEN.finditer(right)]
        if len(tokens) != 2 + 2 * len(names):
            return [], None
        taxable = _dec(tokens[0])
        pairs = [(tokens[1 + 2 * k], tokens[2 + 2 * k]) for k in range(len(names))]
        row_total = _dec(tokens[-1])
        if taxable is None or row_total is None or any(not p.endswith("%") or a.endswith("%") for p, a in pairs):
            return [], None
        values: dict[str, str | None] = {"igst": None, "cgst": None, "sgst": None, "cess": None}
        per: dict[str, Decimal] = {}
        taxes = Decimal(0)
        for name, (pct, amt) in zip(names, pairs, strict=True):
            rate, tax = _dec(pct[:-1]), _dec(amt)
            if rate is None or tax is None or (taxable * rate / HUNDRED).quantize(PAISE, ROUND_HALF_UP) != tax:
                return [], None
            values[_FIELD[name]] = _s(tax)
            per[_FIELD[name]] = rate
            taxes += tax
        if taxable + taxes != row_total:
            return [], None
        code_cell = next((c for c in row if code_head.x0 - 10 <= c.x0 < (after_code or code_head.x1 + 40)), None)
        code_text = (cut(code_cell, after_code)[0] if after_code else code_cell.text) if code_cell else ""
        hsn_text = code_text if hsn.fullmatch(code_text) else None
        quantity = None
        if qty_head is not None:
            q = [c.text for c in row if qty_head.x0 - 8 <= (c.x0 + c.x1) / 2 <= (qty_end or qty_head.x1 + 30)]
            if len(q) == 1 and re.fullmatch(r"\d+(?:\.\d+)?", q[0]):
                quantity = q[0]
        unclear = {k for k, v in (("hsn", hsn_text), ("quantity", quantity)) if v is None}
        lines.append(ExtractedLine(page=page, description=_description(item.group(2)), hsn=hsn_text, quantity=quantity,
                                   taxable_value=_s(taxable), gst_rate=_rate_total(per), unclear=frozenset(unclear),
                                   **values))
    return lines, printed_total


# --- tax column items -------------------------------------------------------------------------------------------

NUMBER = re.compile(r"^-?[\d,]*\d(?:\.\d{1,2})?$")
AT_RATE = re.compile(r"^@\s*(\d{1,2}(?:\.\d{1,2})?)\s*%$")


def _tax_column_items(page: int, rows: list[Row], hsn: re.Pattern):
    heads: dict[str, Cell] = {}
    start = None
    for i, row in enumerate(rows):
        for c in row:
            name = c.text.casefold()
            if name in ("sgst", "cgst", "igst", "total") or name.startswith("taxable"):
                heads.setdefault("taxable" if name.startswith("taxable") else name, c)
            if name in ("sac", "hsn") and "code" not in heads:
                heads["code"] = c
        if {"taxable", "igst", "total", "code"} <= heads.keys():
            start = i + 1
            break
    if start is None or not ({"sgst", "cgst"} <= heads.keys()):
        return None

    def column(cell: Cell) -> str | None:
        centre = (cell.x0 + cell.x1) / 2
        name, head = min(((k, v) for k, v in heads.items() if k != "code"),
                         key=lambda kv: abs((kv[1].x0 + kv[1].x1) / 2 - centre))
        return name if abs((head.x0 + head.x1) / 2 - centre) <= COLUMN_REACH else None

    lines, totals, printed = [], [], None
    for n in range(start, len(rows)):
        row = rows[n]
        if re.match(r"^total\s*\(", row[0].text, re.I):
            got = {column(c): _dec(c.text) for c in row[1:] if NUMBER.match(c.text)}
            printed = got.get("total")
            break
        code = next((c.text for c in row if SAC.match(c.text) or (hsn.fullmatch(c.text) and c.x0 >= heads["code"].x0 - 10)), None)
        if not (code and re.fullmatch(r"\d{1,3}", row[0].text) and row[0].x1 < heads["code"].x0):
            continue
        values = {column(c): _dec(c.text) for c in row[1:] if NUMBER.match(c.text) and c.text != code}
        above = rows[n - 1] if n - 1 >= start else []
        below = rows[n + 1] if n + 1 < len(rows) else []
        taxes = {column(c): _dec(c.text) for c in above if NUMBER.match(c.text) and column(c) in TAX_COLUMNS}
        rates = {column(c): Decimal(AT_RATE.match(c.text).group(1)) for c in below if AT_RATE.match(c.text)}
        taxable, total = values.get("taxable"), values.get("total")
        if taxable is None or total is None or any(v is None for v in taxes.values()):
            return [], None
        if taxable + sum(taxes.values(), Decimal()) != total:
            return [], None
        totals.append(total)
        if not taxable and not total:
            continue  # a fee not charged this month
        before = rows[n - 2] if n - 2 >= start else []
        lead = [before] if before and all(c.x1 < heads["code"].x0 and not NUMBER.match(c.text) for c in before) else []
        words = [c.text for r in (*lead, above, row, below) for c in r
                 if c.x1 < heads["code"].x0 and not NUMBER.match(c.text) and not AT_RATE.match(c.text)]
        charged = {k: v for k, v in taxes.items() if v}
        per = {k: rates[k] for k in charged if k in rates}
        unclear = {"gst_rate"} if set(per) != set(charged) else set()
        lines.append(ExtractedLine(
            page=page, description=_description(" ".join(words)), hsn=code if hsn.fullmatch(code) else None,
            quantity=None, taxable_value=_s(taxable), gst_rate=_rate_total(per) if per else None,
            unclear=frozenset(unclear | ({"hsn"} if not hsn.fullmatch(code) else set())),
            **{k: (_s(charged[k]) if k in charged else None) for k in ("igst", "cgst", "sgst", "cess")}))
    if printed is None or not totals or sum(totals, Decimal()) != printed:
        return [], None
    return lines, _s(printed)
