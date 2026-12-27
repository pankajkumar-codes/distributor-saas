"""A layout of the seller's own sales invoices (#852), from the shape of the owner's real November 2026 PDFs with made-up
names and amounts (the real files are never committed):

- an item table with HSN and quantity but no taxable value (SL, Product Description, HSN, QTY, MRP, Rate, Disc., Total);
- the lines' tax in an HSN summary whose headings are stacked over two rows ("Taxable" over "Value", "CGST" over "Amount");
- the GST rate printed as the rate of each half ("9%" beside CGST and SGST of 9% each);
- no place of supply and no unit printed, and the total labelled "Total Payable (In Figures)".
"""

import re
from decimal import Decimal

from app.modules.imports.parsing import parse
from app.modules.imports.pdf import Limits, TextLayerReader, to_table
from app.modules.imports.pdf.derive import derive, line_rate
from app.modules.imports.pdf.interface import ExtractedLine
from app.modules.imports.readers.own_pdf import OwnPdfReader

from .fixtures.pdf import BUYER, SELLER, pdf

HSN = re.compile("^[0-9]{4,8}$")
LIMITS = Limits(max_pages=5, max_chars_per_page=5000, max_documents=10, max_seconds=30)


def own_page(rate="9%", qty="2", igst=False, seller=SELLER, item="1000.00", payable="1180.00"):
    tax = ([(455, 300, "IGST"), (450, 288, "Amount"), (461, 276, "180.00")] if igst else
           [(455, 300, "CGST"), (502, 300, "SGST"), (450, 288, "Amount"), (496, 288, "Amount"),
            (461, 276, "90.00"), (506, 276, "90.00")])
    return [
        (40, 780, "TAX INVOICE"), (40, 766, "Demo Seller Essentials"), (40, 754, f"GSTIN: {seller}"),
        (330, 766, "INVOICE NO. - DS/11/26-27/0007"), (330, 754, "DATE: 06.11.2026"),
        (40, 730, "Bill To:"), (40, 718, "Demo Buyer Salon"), (40, 706, f"GSTIN: {BUYER}"),
        (270, 680, "ORDER DETAILS"),
        (29, 660, "SL"), (125, 660, "Product Description"), (313, 660, "HSN"), (363, 660, "QTY"),
        (409, 660, "MRP"), (456, 660, "Rate"), (502, 660, "Disc."), (550, 660, "Total"),
        (31, 646, "1"), (47, 646, "Demo Hair Serum 100 ML"), (308, 646, "330590"), (366, 646, qty),
        (403, 646, "1180.00"), (451, 646, "1000.00"), (505, 646, "0%"), (550, 646, item),
        (437, 620, "Total Amount"), (550, 620, item),
        (423, 606, "ADD SGST"), (507, 606, "9%"), (560, 606, "90.00"),
        (423, 592, "ADD CGST"), (507, 592, "9%"), (560, 592, "90.00"),
        (429, 578, "Total Payable (In Figures)"), (550, 578, payable),
        (355, 300, "Taxable"), (402, 300, "Taxable"), (543, 300, "Total Tax"),
        (302, 294, "HSN / SAC"),
        (361, 288, "Value"), (410, 288, "Rate"), (552, 288, "Amt."),
        (308, 276, "330590"), (356, 276, "1000.00"), (411, 276, rate), (555, 276, "180.00"),
        *tax,
    ]


def read(items):
    return TextLayerReader(HSN).read(pdf([items]), LIMITS)


def test_the_hsn_summary_under_stacked_headings_gives_the_line_and_the_item_table_its_quantity():
    (inv,) = read(own_page()).invoices
    (line,) = inv.lines
    assert (line.hsn, line.quantity, line.taxable_value, line.cgst, line.sgst) == ("330590", "2", "1000.00", "90.00", "90.00")
    assert (inv.doc_number, inv.invoice_total) == ("DS/11/26-27/0007", "1180.00")
    assert line.unclear == frozenset()  # no unit column: not unclear, the unit is chosen in Settings


def test_a_rate_printed_per_half_is_doubled_only_when_the_amounts_prove_it():
    (inv,) = read(own_page(rate="9%")).invoices
    assert derive(inv).lines[0].gst_rate == "18"
    (inv,) = read(own_page(rate="18%")).invoices
    assert derive(inv).lines[0].gst_rate == "18"  # the total rate is kept
    odd = ExtractedLine(page=1, description=None, hsn="330590", quantity="1", unit=None, taxable_value="1000.00",
                        gst_rate="9", igst=None, cgst="50.00", sgst="50.00", cess=None, unclear=frozenset())
    assert line_rate(odd).gst_rate == "9"  # neither fits: left for the arithmetic checks to show


def test_cgst_and_sgst_with_no_place_printed_is_the_sellers_state_and_igst_stays_unclear():
    (inv,) = read(own_page()).invoices
    assert inv.place_of_supply is None and "place_of_supply" in inv.unclear
    got = derive(inv)
    assert got.place_of_supply == SELLER[:2] and "place_of_supply" not in got.unclear
    (inv,) = read(own_page(igst=True)).invoices
    assert derive(inv).place_of_supply is None and "place_of_supply" in derive(inv).unclear


def test_a_quantity_the_item_table_does_not_print_is_unclear_and_the_row_is_held():
    (inv,) = read(own_page(qty="")).invoices
    assert inv.lines[0].quantity is None and "quantity" in inv.lines[0].unclear
    reader = OwnPdfReader()
    (row,) = parse(to_table((derive(inv),), filename="x.pdf", pdf=b""), reader.profile()).rows
    assert row.status.value == "valid" and reader.classify(row)[1] == "pdf_unclear"  # held, never guessed


def test_a_whole_line_with_no_unit_printed_is_used_and_not_held_for_its_unit():
    (inv,) = read(own_page()).invoices
    reader = OwnPdfReader()
    rows = [r for r in parse(to_table((derive(inv),), filename="x.pdf", pdf=b""), reader.profile()).rows
            if r.status.value == "valid"]
    assert len(rows) == 1 and reader.classify(rows[0]) is None
    assert Decimal(rows[0].normalized["taxable_value"]) == Decimal("1000.00")


def test_the_item_tables_amount_is_the_value_when_the_invoice_total_proves_it():
    """#864: an item table printing the discounted amount over an HSN summary printing another value."""
    (inv,) = read(own_page(item="995.00", payable="1175.00")).invoices  # 995 + 180 tax = the printed total
    line = derive(inv).lines[0]
    assert (line.taxable_value, line.cgst, line.sgst, line.gst_rate) == ("995.00", "90.00", "90.00", "18")
    (inv,) = read(own_page(item="995.00", payable="1180.00")).invoices  # the summary's 1000 + 180 is the total
    assert derive(inv).lines[0].taxable_value == "1000.00"
    (inv,) = read(own_page()).invoices  # both agree: nothing changes
    assert derive(inv).lines[0].taxable_value == "1000.00"
