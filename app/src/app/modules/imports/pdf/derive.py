"""Two facts an own sales invoice proves without printing them (#852). Pure functions: an invoice in, an invoice out.

Kept apart from `extract`, which only reads what is printed, so each rule is named and tested on its own:

- The GST rate of a line whose printed rate is the rate of each half. Some invoices print "9%" beside CGST 1048.73 and
  SGST 1048.73 on a taxable value of 11652.54: 9% of the value is each half, so the line's rate is 18%. The rate is
  doubled only when the printed CGST and SGST amounts prove it (each within a paisa of value x printed rate, and their
  sum not); when the sum matches the printed rate, the rate is kept; when neither does, nothing changes and the
  arithmetic checks later say so. Never on a line with IGST, or with only one of the two halves.
- The place of supply of an invoice that prints none but charges CGST and SGST and no IGST: CGST and SGST are only
  charged on a supply within the seller's state (IGST Act s.8), so the place of supply is the seller's state, the first
  two digits of the seller's GSTIN. An invoice with IGST, or with no tax at all, keeps the place of supply unclear.
"""

from dataclasses import replace
from decimal import Decimal, InvalidOperation

from .interface import ExtractedInvoice, ExtractedLine

PAISA = Decimal("0.01")
HUNDRED = Decimal(100)


def _dec(value: str | None) -> Decimal | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _near(a: Decimal, b: Decimal) -> bool:
    return abs(a - b) <= PAISA


def line_rate(line: ExtractedLine) -> ExtractedLine:
    value, rate = _dec(line.taxable_value), _dec(line.gst_rate)
    cgst, sgst, igst = _dec(line.cgst), _dec(line.sgst), _dec(line.igst)
    if value is None or rate is None or cgst is None or sgst is None or (igst is not None and igst != 0):
        return line
    half = (value * rate / HUNDRED).quantize(PAISA)
    if _near(half, cgst) and _near(half, sgst) and not _near(half, cgst + sgst):
        return replace(line, gst_rate=format((rate * 2).normalize(), "f"))
    return line


def _intra_state(lines: tuple[ExtractedLine, ...]) -> bool:
    def charged(v: str | None) -> bool:
        d = _dec(v)
        return d is not None and d != 0

    return bool(lines) and all(charged(ln.cgst) and charged(ln.sgst) and not charged(ln.igst) for ln in lines)


def derive(inv: ExtractedInvoice) -> ExtractedInvoice:
    lines = tuple(line_rate(ln) for ln in inv.lines)
    out = replace(inv, lines=lines)
    if inv.place_of_supply is None and inv.seller_gstin and _intra_state(lines) and "place_of_supply" in inv.unclear:
        out = replace(out, place_of_supply=inv.seller_gstin[:2], unclear=inv.unclear - {"place_of_supply"})
    return out
