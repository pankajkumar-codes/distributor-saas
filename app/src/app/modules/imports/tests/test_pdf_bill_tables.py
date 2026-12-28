"""Three more supplier-bill tables (#901), rebuilt with made-up items, numbers and GSTINs from the shape of real
October and November 2026 bills (the real files are never committed): a marketplace tax invoice whose figures run
together, a service fee invoice or credit note read from its subtotals, and a Tally bill with scheme discounts."""

import re

import pytest

from app.modules.imports.pdf import Limits, TextLayerReader
from app.modules.imports.pdf.bill_tables import lines_for_bill
from app.modules.imports.pdf.layout import Cell

from .fixtures.pdf import pdf

HSN = re.compile("^[0-9]{4}([0-9]{2}){0,2}$")
LIMITS = Limits(max_pages=5, max_chars_per_page=5000, max_documents=10, max_seconds=30)
SUPPLIER = "19DEMOS1234S1Z5"
OWN = "19DEMOB5678B1Z1"


def row(*cells):
    return [Cell(text, x0, x1) for x0, x1, text in cells]


# --- a marketplace tax invoice: one item over several rows, figures run together ------------------------------

HEADING = [
    row((43, 54, "Sl."), (362, 376, "Net"), (408, 423, "Tax"), (430, 445, "Tax"), (457, 472, "Tax"), (502, 524, "Total")),
    row((57, 107, "Description"), (298, 359, "Unit PriceQty")),
    row((43, 55, "No"), (362, 396, "Amount"), (408, 451, "RateType"), (457, 491, "Amount"), (502, 536, "Amount")),
]


def two_tax_item():
    """Four reams at ₹228.82 printed as "₹228.824" (price and quantity together), CGST and SGST on two rows."""
    return HEADING + [
        row((50, 54, "1"), (63, 278, "Demo Copier Paper - A4, 75 GSM, 500 Sheets |")),
        row((63, 197, "B00DEMO123 ( B00DEMO123 )"), (317, 363, "₹228.824"), (372, 404, "₹915.28"), (415, 428, "9%"),
            (437, 462, "CGST"), (469, 550, "₹82.36₹1,080.00")),
        row((63, 125, "HSN:48021010")),
        row((415, 428, "9%"), (438, 462, "SGST"), (469, 498, "₹82.36")),
        row((43, 76, "TOTAL:"), (468, 551, "₹164.72₹1,080.00")),
        row((43, 140, "Amount in Words:")),
    ]


def test_a_marketplace_item_over_several_rows_gives_its_line_and_the_bills_total():
    (line,), total = lines_for_bill(1, two_tax_item(), HSN)
    assert (line.description, line.hsn, line.quantity, line.taxable_value, line.gst_rate) == (
        "Demo Copier Paper - A4, 75 GSM, 500 Sheets", "48021010", "4", "915.28", "18")
    assert (line.cgst, line.sgst, line.igst) == ("82.36", "82.36", None)
    assert total == "1080.00" and not line.unclear


def test_a_service_with_no_hsn_printed_gives_its_line_with_the_hsn_left_to_type():
    rows = HEADING + [
        row((50, 54, "1"), (64, 241, "Printer Installation Service | B0DEMO4567 ("), (319, 352, "₹363.56"),
            (360, 363, "1"), (374, 406, "₹363.56"), (415, 432, "18%"), (474, 502, "₹65.44"), (512, 548, "₹429.00")),
        row((443, 464, "IGST")),
        row((43, 76, "TOTAL:"), (477, 551, "₹65.44₹429.00")),
    ]
    (line,), total = lines_for_bill(1, rows, HSN)
    assert (line.description, line.hsn, line.igst, line.gst_rate, total) == (
        "Printer Installation Service", None, "65.44", "18", "429.00")
    assert line.unclear == {"hsn"}


def test_an_item_that_does_not_add_up_gives_no_lines_at_all():
    rows = two_tax_item()
    rows[4] = row((63, 197, "B00DEMO123 ( B00DEMO123 )"), (317, 363, "₹228.824"), (372, 404, "₹915.28"),
                  (415, 428, "9%"), (437, 462, "CGST"), (469, 550, "₹82.36₹1,090.00"))
    assert lines_for_bill(1, rows, HSN) == ([], None)


def test_items_that_do_not_add_up_to_the_printed_total_give_no_lines():
    rows = two_tax_item()
    rows[7] = row((43, 76, "TOTAL:"), (468, 551, "₹164.72₹1,180.00"))
    assert lines_for_bill(1, rows, HSN) == ([], None)


# --- a Tally bill with scheme discounts: one row per item, the taxable figures run together ---------------------

TALLY_HEADING = row((38, 44, "Sl"), (142, 211, "Description of Goods"), (312, 342, "HSN/SAC"), (356, 380, "MRP"),
                    (442, 454, "Pcs"), (468, 485, "Rate/"), (663, 679, "Total"), (703, 729, "Taxable"),
                    (754, 774, "CGST"), (787, 824, "SGST/UTGST"), (837, 853, "Total"))


def hsn_and_mrp(hsn, mrp):
    """An HSN code with the MRP printed straight after it: one cell, cut where the MRP column starts."""
    text = hsn + mrp
    edges = tuple(316 + 4.1 * n for n in range(len(hsn))) + tuple(357 + 4.1 * n for n in range(len(mrp)))
    return Cell(text, 316, 367, edges)


def tally_rows(second_sgst="47.43"):
    return [
        TALLY_HEADING,
        [Cell("1Demo Gold Facial Kit 1000g", 41, 136), hsn_and_mrp("33041000", "3,500"), Cell("1", 457, 462),
         Cell("718.98", 670, 692), Cell("1,438.199%129.449%129.44", 719, 827), Cell("1,697.07", 834, 862)],
        [Cell("2Demo Dandruff Shampoo 200ml", 41, 190), hsn_and_mrp("33051010", "550"), Cell("3", 457, 462),
         Cell("274.28", 670, 692), Cell("868.572.50%", 725, 760), Cell("21.712.50%", 769, 800), Cell("21.71", 809, 827),
         Cell("911.99", 840, 862)],
        [Cell("3Demo Hair Masque 100g", 41, 178), hsn_and_mrp("33059019", "375"), Cell("3", 457, 462),
         Cell("526.959%", 725, 760), Cell("47.439%", 769, 800), Cell(second_sgst, 809, 827), Cell("621.81", 840, 862)],
        row((47, 62, "Less :"), (274, 310, "Round Off"), (724, 745, "(-)0.07")),
        row((297, 313, "Total"), (451, 461, "7"), (643, 741, "0.003230.80")),
    ]


def test_a_tally_bill_with_scheme_discounts_gives_each_items_taxable_value_and_taxes():
    lines, total = lines_for_bill(1, tally_rows(), HSN)
    assert [(ln.description, ln.hsn, ln.quantity, ln.taxable_value, ln.gst_rate, ln.cgst, ln.sgst) for ln in lines] == [
        ("Demo Gold Facial Kit 1000g", "33041000", "1", "1438.19", "18", "129.44", "129.44"),
        ("Demo Dandruff Shampoo 200ml", "33051010", "3", "868.57", "5.00", "21.71", "21.71"),
        ("Demo Hair Masque 100g", "33059019", "3", "526.95", "18", "47.43", "47.43"),
    ]
    assert total == "3230.80"


def test_a_tally_row_whose_tax_is_not_its_rate_of_the_taxable_value_gives_no_lines():
    assert lines_for_bill(1, tally_rows(second_sgst="47.53"), HSN) == ([], None)


# --- whole PDFs: a fee invoice and its credit note, read from their subtotals -----------------------------------

def read(pages, supplier_bill=True):
    return TextLayerReader(HSN, supplier_bill=supplier_bill).read(pdf(pages), LIMITS)


def fee_page(title="Tax Invoice", number="XX-2627-0000001", sign="", igst="48.06", total="315.06"):
    label = "Credit Note Number" if title == "Credit Note" else "Invoice Number"
    return [
        (467, 780, title),
        (330, 766, f"{label}: {number}"),
        (330, 754, "Invoice Date: 31/10/2026"),
        (44, 740, "Demo Marketplace Services Private Limited"),
        (44, 728, f"GST Registration No: {SUPPLIER}"),
        (44, 712, "Bill to"),
        (44, 700, f"GSTIN: {OWN}"),
        (43, 680, "SI No"), (73, 680, "Category of Service"), (175, 680, "Description of Service"), (370, 680, "Amount"),
        (43, 666, "1."), (73, 666, "996812"), (175, 666, "Demo Weight Handling Fee"), (370, 666, f"{sign}INR 267.00"),
        (175, 654, "IGST"), (331, 654, "18.00%"), (376, 654, f"{sign}INR {igst}"),
        (218, 630, f"Subtotal of fees amount {sign}INR 267.00"),
        (218, 618, "Subtotal for IGST"), (346, 618, f"{sign}INR 48.06"),
        (218, 606, "Subtotal of GST amount"), (346, 606, f"{sign}INR 48.06"),
        (233, 594, f"Total Invoice amount {sign}INR {total}"),
    ]


def test_a_fee_invoice_gives_one_line_from_its_subtotals_and_its_total():
    (inv,) = read([fee_page()]).invoices
    (line,) = inv.lines
    assert (line.description, line.hsn, line.taxable_value, line.gst_rate, line.igst) == (
        "Demo Weight Handling Fee", "996812", "267.00", "18.00", "48.06")
    assert inv.invoice_total == "315.06" and "lines" not in inv.unclear


def test_a_fee_credit_note_gives_its_amounts_as_printed_without_the_minus():
    (inv,) = read([fee_page(title="Credit Note", number="XX-C-27-0000001", sign="-")]).invoices
    (line,) = inv.lines
    assert (inv.doc_type, line.taxable_value, line.igst, inv.invoice_total) == ("Credit note", "267.00", "48.06", "315.06")


def test_fee_subtotals_that_do_not_add_up_give_no_lines():
    (inv,) = read([fee_page(total="316.06")]).invoices
    assert inv.lines == () and "lines" in inv.unclear


def test_an_own_invoice_upload_never_reads_these_tables():
    (inv,) = read([fee_page()], supplier_bill=False).invoices
    assert inv.lines == ()


@pytest.mark.parametrize("payment", ["Date & Time: 09/10/2026, 21:20:30", "Payment Date: 09/10/2026"])
def test_a_payments_date_is_not_the_bills_own(payment):
    page = [(40, 780, "TAX INVOICE"), (40, 766, f"GSTIN: {SUPPLIER}"), (330, 766, "Invoice No: X-3"),
            (330, 754, "Invoice Date : 15.10.2026"), (40, 600, payment)]
    (inv,) = read([page]).invoices
    assert inv.doc_date == "15-10-2026" and "doc_date" not in inv.unclear
