"""The annual return worksheet as an Excel file (#706), in the order of the GSTR-9 form. Pure: it writes the figures the
screen shows and computes nothing.

Every cell is a number (from the stored figures) or text stored as a plain string, never a formula. The file says what it
is: a check to compare with the GST portal, not a filing; whether the table mapping is confirmed; which returns were left
out; and when it was made.
"""

from dataclasses import dataclass
from decimal import Decimal
from io import BytesIO

from openpyxl import Workbook

from .annual import NOT_BUILT, Worksheet
from .gstr3b.excel import _num, _text

HEAD_TITLES = ("Taxable value", "IGST", "CGST", "SGST", "Cess")
HEADS = ("taxable_value", "igst", "cgst", "sgst", "cess")
WIDE, NARROW = 60, 18  # column widths
LABEL = "Annual return (GSTR-9) worksheet. A check to compare with the GST portal, not a filing."
MAPPING_NOTE = {
    # GSTR-9 FAQ Q18-Q21: the portal fills Tables 4, 5, 6A, 8A and 9 from filed returns, so this sheet is a check
    # beside the portal's figures (#858). No status claims that a CA confirmed anything.
    "provisional": "Check each figure against the portal's auto-filled value. Fill only the tables relevant to your"
                   " business.",
    "expert_confirmed": "Check each figure against the portal's auto-filled value. Fill only the tables relevant to"
                        " your business.",
    "ca_confirmed": "Check each figure against the portal's auto-filled value. Fill only the tables relevant to your"
                    " business.",
}


@dataclass(frozen=True)
class AnnualSheet:
    gstin: str
    fy: str
    generated_at: str
    mapping_status: str
    worksheet: Worksheet
    not_counted: tuple[str, ...]


def _amounts(ws, row: int, col: int, amounts, heads=HEADS) -> None:
    for i, h in enumerate(heads, col):
        _num(ws, row, i, getattr(amounts, h))


def render(m: AnnualSheet) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "GSTR-9 worksheet"
    ws.column_dimensions["A"].width = WIDE
    for col in "BCDEFGHI":
        ws.column_dimensions[col].width = NARROW
    r = 1
    for line in (LABEL, f"GSTIN {m.gstin}, financial year {m.fy}. File made on {m.generated_at}.",
                 MAPPING_NOTE[m.mapping_status],
                 f"Counted: {m.worksheet.gstr1_counted} GSTR-1 or IFF and {m.worksheet.gstr3b_counted} GSTR-3B marked filed"
                 " in Kartaa."):  # fmt: skip
        _text(ws, r, 1, line, bold=r == 1)
        r += 1
    for left in m.not_counted:
        _text(ws, r, 1, f"Not counted: {left}.")
        r += 1
    for period in m.worksheet.gstr3b_without_worksheet:
        _text(ws, r, 1, f"Not counted: {period} GSTR-3B was marked filed with no worksheet in Kartaa.")
        r += 1
    r += 1

    _text(ws, r, 1, "GSTR-9 table", bold=True)
    for i, title in enumerate(HEAD_TITLES, 2):
        _text(ws, r, i, title, bold=True)
    _text(ws, r, len(HEAD_TITLES) + 2, "From", bold=True)
    r += 1
    for ln in m.worksheet.lines:
        _text(ws, r, 1, f"{ln.code}  {ln.label}")
        _amounts(ws, r, 2 if ln.has_taxable_value else 3, ln.amounts, HEADS if ln.has_taxable_value else HEADS[1:])
        source = "GSTR-1" if ln.source == "GSTR1" else "GSTR-3B"
        _text(ws, r, len(HEAD_TITLES) + 2, f"{source}, {ln.returns} filed" if ln.returns else "None")
        r += 1
    r += 1

    _text(ws, r, 1, "Table 17: HSN summary of outward supplies. The portal does not fill this table.", bold=True)
    r += 1
    for i, title in enumerate(("HSN", "Unit", "Rate %", "Quantity", *HEAD_TITLES), 1):
        _text(ws, r, i, title, bold=True)
    r += 1
    for h in m.worksheet.hsn:
        _text(ws, r, 1, h.hsn)
        _text(ws, r, 2, h.uqc)
        ws.cell(row=r, column=3, value=Decimal(h.rate))
        ws.cell(row=r, column=4, value=Decimal(h.quantity))
        _amounts(ws, r, 5, h.amounts)
        r += 1
    r += 1

    _text(ws, r, 1, "Fill these on the portal: Kartaa does not hold them", bold=True)
    r += 1
    for tables, reason in NOT_BUILT:
        _text(ws, r, 1, f"Table {tables}: {reason}")
        r += 1
    out = BytesIO()
    wb.save(out)
    return out.getvalue()
