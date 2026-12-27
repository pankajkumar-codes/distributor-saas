"""Supplier bill layouts from real November 2026 bills (#851), rebuilt here with made-up names, numbers and GSTINs: the
real files are never committed. The geometry (where each label and column sits) follows the real bills."""

import re

import pytest

from app.modules.imports.pdf import Limits, PdfRefused, TextLayerReader

from .fixtures.pdf import pdf

HSN = re.compile("^[0-9]{4}([0-9]{2}){0,2}$")
LIMITS = Limits(max_pages=5, max_chars_per_page=5000, max_documents=10, max_seconds=30)
SUPPLIER = "19DEMOS1234S1Z5"
OWN = "19DEMOB5678B1Z1"
OTHER = "29DEMOC9999C1Z1"


def read(pages, supplier_bill=True):
    return TextLayerReader(HSN, supplier_bill=supplier_bill).read(pdf(pages), LIMITS)


def tally_page():
    """A Tally "Tax Invoice": letterhead beside "Invoice No." and "Dated" over their values, "Buyer's Order No." in the
    seller's block, an item table with no tax columns ("Amount" is the value before tax), a line number printed against
    the item, Shipped and Billed quantities, a batch row with no amount, tax rows under the items, an HSN summary table,
    and the supplier's name over "Authorised Signatory"."""
    return [
        (267, 780, "Tax Invoice"),
        (90, 766, "DEMO HAIR SUPPLIES"), (345, 766, "Invoice No."), (462, 766, "Dated"),
        (90, 754, "12 Made-up Lane"), (345, 754, "DH/GST-101/26-27"), (462, 754, "5-Nov-26"),
        (90, 742, "Kolkata 700001"), (345, 742, "Buyer's Order No."), (462, 742, "Dated"),
        (90, 730, f"GSTIN/UIN: {SUPPLIER}"),
        (90, 718, "Customer Care : 0000000000"),
        (20, 700, "Consignee (Ship to)"), (20, 688, "Demo Salon Shop"),
        (20, 676, "GSTIN/UIN"), (104, 676, OWN),
        (20, 660, "Buyer (Bill to)"), (20, 648, "Demo Salon Shop"),
        (20, 636, "GSTIN/UIN"), (104, 636, OWN),
        (20, 624, "Place of Supply"), (104, 624, "West Bengal"),
        (20, 600, "Sl"), (118, 600, "Description of Goods"), (284, 600, "HSN/SAC"), (355, 600, "Quantity"),
        (430, 600, "Rate"), (465, 600, "per"), (529, 600, "Amount"),
        (20, 590, "No."), (332, 590, "Shipped"), (383, 590, "Billed"),
        (24, 576, "1DEMO KERATIN TREATMENT 1000ML"), (283, 576, "330590"), (340, 576, "1 PCS"), (386, 576, "1 PCS"),
        (420, 576, "1,000.00"), (464, 576, "PCS"), (531, 576, "1,000.00"),
        (24, 564, "2DEMO KERATIN TREATMENT 1000ML"), (283, 564, "330590"), (340, 564, "1 PCS"), (386, 564, "1 PCS"),
        (24, 552, "3DEMO HAIR MASK"), (283, 552, "330510"), (340, 552, "24 PCS"), (386, 552, "24 PCS"),
        (425, 552, "50.00"), (464, 552, "PCS"), (536, 552, "1,200.00"),
        (34, 540, "300ML @ 650"),
        (531, 528, "2,200.00"),
        (250, 516, "CGST"), (536, 516, "128.00"),
        (251, 504, "SGST"), (536, 504, "128.00"),
        (209, 492, "Round Off (+/-)"), (556, 492, "0.00"),
        (258, 480, "Total"), (340, 480, "26 PCS"), (386, 480, "26 PCS"), (515, 480, "Rs. 2,456.00"),
        (98, 450, "HSN/SAC"), (353, 450, "Taxable"), (411, 450, "CGST"), (466, 450, "SGST/UTGST"),
        (97, 438, "330590"), (351, 438, "1,000.00"), (404, 438, "9%"), (421, 438, "90.00"),
        (97, 426, "330510"), (351, 426, "1,200.00"), (392, 426, "2.50%"), (434, 426, "30.00"),
        (468, 400, "for DEMO HAIR SUPPLIES"),
        (20, 388, "Declaration"),
        (507, 376, "Authorised Signatory"),
    ]


def test_a_tally_bill_gives_the_supplier_the_number_the_date_and_the_items():
    (inv,) = read([tally_page()]).invoices
    assert (inv.seller_gstin, inv.seller_name, inv.buyer_gstin) == (SUPPLIER, "DEMO HAIR SUPPLIES", OWN)
    assert (inv.doc_number, inv.doc_date, inv.invoice_total) == ("DH/GST-101/26-27", "05-11-2026", "2456.00")
    got = [(ln.description, ln.hsn, ln.quantity, ln.unit, ln.taxable_value) for ln in inv.lines]
    assert got == [
        ("DEMO KERATIN TREATMENT 1000ML", "330590", "1", "PCS", "1000.00"),
        ("DEMO KERATIN TREATMENT 1000ML", "330590", "1", "PCS", None),  # as printed: no amount, left to check
        ("DEMO HAIR MASK 300ML @ 650", "330510", "24", "PCS", "1200.00"),
    ]  # no line from the sub-total, the tax rows, the round-off or the HSN summary table
    assert "taxable_value" in inv.lines[1].unclear and all("gst_rate" in ln.unclear for ln in inv.lines)


def test_a_letterhead_beside_the_buyer_column_stays_the_suppliers():
    """Two-column header ("SUPPLIER | Buyer (Bill to) | Consignee"): the GSTIN under the letterhead is the supplier's."""
    page = [
        (359, 780, "Tax Invoice"),
        (37, 766, "Invoice No."), (116, 766, ":DT/0042"), (681, 766, "Invoice Date."), (760, 766, ":16-Nov-26"),
        (38, 752, "DEMO TRADING PRIVATE LIMITED"), (314, 752, "Buyer (Bill to)"), (590, 752, "Consignee (Ship to)"),
        (38, 740, "Customer Care - 0000000000"), (314, 740, "DEMO SALON SHOP"), (590, 740, "DEMO SALON SHOP"),
        (38, 728, f"GSTIN/UIN: {SUPPLIER}"), (590, 728, "GSTIN/UIN"), (683, 728, f":{OWN}"),
        (314, 716, "GSTIN/UIN"), (407, 716, f":{OWN}"),
    ]
    (inv,) = read([page]).invoices
    assert (inv.seller_gstin, inv.buyer_gstin, inv.doc_number, inv.doc_date) == (SUPPLIER, OWN, "DT/0042", "16-11-2026")


def amazon_pages():
    first = [
        (300, 780, "Tax Invoice/Bill of Supply/Cash Memo"),
        (40, 740, "Sold By :"), (330, 740, "Billing Address :"),
        (40, 728, "DEMO RETAIL LIMITED"), (330, 728, "Demo Salon Shop"),
        (40, 716, f"GST Registration No: {SUPPLIER}"), (330, 716, f"GST Registration No: {OWN}"),
        (40, 690, "Order Date: 10.11.2026"), (330, 690, "Invoice Number : DR1-0001"),
        (330, 678, "Invoice Date : 11.11.2026"),
    ]
    second = [(300, 780, "Tax Invoice/Bill of Supply/Cash Memo"), (330, 740, "For DEMO RETAIL LIMITED:"),
              (330, 728, "Authorized Signatory")]
    return [first, second]


def test_a_second_page_that_only_repeats_the_title_continues_a_supplier_bill():
    (inv,) = read(amazon_pages()).invoices
    assert inv.pages == (1, 2) and (inv.seller_gstin, inv.seller_name) == (SUPPLIER, "DEMO RETAIL LIMITED")
    assert (inv.doc_number, inv.doc_date) == ("DR1-0001", "11-11-2026")  # the invoice date, not the order date


def test_the_same_pages_are_still_refused_as_own_invoices():
    """Own sales invoices keep the strict rule: a titled page with no number is a boundary never guessed."""
    with pytest.raises(PdfRefused) as e:
        read(amazon_pages(), supplier_bill=False)
    assert e.value.code == "ambiguous_split"


def test_a_supplier_bill_that_cannot_be_split_gives_no_invoice_instead_of_a_refusal():
    pages = amazon_pages()
    pages[1] = [*pages[1], (330, 690, "Invoice Date : 12.11.2026")]  # a date of its own: a real boundary question
    assert read(pages).invoices == ()


def test_an_amount_column_beside_tax_columns_is_never_the_value_before_tax():
    page = [
        (40, 780, "TAX INVOICE"), (40, 766, f"GSTIN: {SUPPLIER}"), (330, 766, "Invoice No: X-1"),
        (40, 700, "Description"), (190, 700, "HSN"), (245, 700, "Qty"), (330, 700, "CGST"), (400, 700, "SGST"),
        (480, 700, "Amount"),
        (40, 686, "Demo item"), (190, 686, "6109"), (245, 686, "2"), (330, 686, "18.00"), (400, 686, "18.00"),
        (480, 686, "236.00"),
    ]
    (inv,) = read([page]).invoices
    assert inv.lines == () and "lines" in inv.unclear  # 236.00 includes tax: not read as the taxable value


def test_a_value_under_a_heading_we_do_not_read_is_not_taken_for_the_next_column():
    page = [
        (40, 780, "TAX INVOICE"), (40, 766, f"GSTIN: {SUPPLIER}"), (330, 766, "Invoice No: X-2"),
        (40, 700, "Description"), (190, 700, "HSN"), (245, 700, "Qty"), (300, 700, "Discount"), (345, 700, "Taxable"),
        (40, 686, "Demo item"), (190, 686, "6109"), (245, 686, "2"), (305, 686, "50.00"),
    ]
    (inv,) = read([page]).invoices
    (line,) = inv.lines
    assert line.taxable_value is None and "taxable_value" in line.unclear  # 50.00 is the discount


@pytest.mark.parametrize(("text", "date"), [("Dated: 5-Nov-26", "05-11-2026"), ("Invoice Date : 11.11.2026", "11-11-2026"),
                                            ("Order Date: 10.11.2026", None), ("Ack Date : 16-Nov-26", None)])
def test_which_dates_are_the_bills_own(text, date):
    page = [(40, 780, "TAX INVOICE"), (40, 766, f"GSTIN: {SUPPLIER}"), (330, 766, "Invoice No: X-3"), (330, 754, text)]
    (inv,) = read([page]).invoices
    assert inv.doc_date == date


def test_a_for_line_without_a_signatory_under_it_is_not_a_name():
    page = [(40, 780, "TAX INVOICE"), (40, 766, f"GSTIN: {SUPPLIER}"), (330, 766, "Invoice No: X-4"),
            (40, 700, "for any queries call us")]
    (inv,) = read([page]).invoices
    assert inv.seller_name is None and OTHER not in (inv.seller_gstin or "")
