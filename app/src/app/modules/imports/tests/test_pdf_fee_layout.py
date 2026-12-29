"""A marketplace fee invoice and its credit note laid out like Flipkart's (#965): the title under a long letterhead, the
credit note's number on the row under its label, a heading printed over three rows with "(%)" alone under "IGST Rate",
and a long description centred on its line. Synthetic: every name, number and amount is made up."""

import re

from app.modules.imports.pdf import Limits, TextLayerReader

from .fixtures.pdf import pdf

HSN = re.compile("^[0-9]{4}([0-9]{2}){0,2}$")
SUPPLIER = "29DEMOF1234F1Z5"
OWN = "19DEMOB5678B1Z1"
LIMITS = Limits(max_pages=5, max_chars_per_page=20000, max_documents=10, max_seconds=10)


def letterhead(title):
    return [(438, 790, "Original For Recipient"), (481, 778, "BILLED FROM:"), (414, 766, "Demo Marketplace Private Limited"),
            (323, 754, "Tower A, Demo Tech Park,"), (347, 742, "Outer Ring Road, Demo Village,"), (526, 730, "Bengaluru"),
            (475, 718, "Karnataka - 560001"), (557, 706, "IN"), (430, 694, "Tel: 000-0000000"),
            (430, 682, "Email ID: help@example.com"), (422, 670, f"GSTIN: {SUPPLIER}"), (405, 658, "CIN: U00000KA2000PTC000000"),
            (467, 646, "PAN: DEMOF1234F"), (240, 630, title)]


def buyer(right):
    return [(42, 616, "BILLED TO:"), (42, 604, "Display Name: DemoBuyer"), (42, 592, "Business Name: Demo Buyer"),
            (42, 580, "Address: 1 Demo Road,"), (42, 568, "Demo Town"), (42, 556, "Place of Supply/State Code: WEST BENGAL, IN-WB"),
            (42, 544, f"GSTIN: {OWN}"), *right]


def heading():
    return [(54, 500, "Service Accounting"), (243, 500, "Net Taxable Value"), (354, 500, "IGST Rate"), (430, 500, "IGST Amount"),
            (532, 500, "Total"), (175, 490, "Description"),
            (54, 480, "Codes"), (243, 480, "(Rs.)"), (354, 480, "(%)"), (430, 480, "(Rs.)"), (537, 480, "(Rs.)")]


def row(y, desc, value, igst, total):
    out = [(54, y, "998599"), (243, y, value), (354, y, "18.0"), (430, y, igst), (537, y, total)]
    return out + ([(175, y, desc)] if desc else [])


def read(items):
    return TextLayerReader(HSN, supplier_bill=True).read(pdf([items]), LIMITS).invoices


def test_a_fee_invoice_reads_its_title_and_every_fee_line_with_a_description_centred_on_its_line():
    right = [(350, 616, "Invoice Date: 31-08-2026"), (350, 604, "Invoice #: DEMOR0000001")]
    lines = [*row(466, "Collection Fee", "10.00", "1.80", "11.80"), (175, 454, "Customer Add-ons Amount"),
             *row(442, None, "20.00", "3.60", "23.60"), (175, 430, "Recovery"), *row(418, "Fixed Fee", "50.00", "9.00", "59.00"),
             (203, 404, "Total"), (243, 404, "80.00"), (430, 404, "14.40"), (537, 404, "94.40"),
             (42, 390, "Total Amount (in words): Ninety Four Rupees and Forty Paise Only.")]
    (inv,) = read(letterhead("Commission/Tax Invoice") + buyer(right) + heading() + lines)
    assert (inv.doc_type, inv.doc_number, inv.doc_date, inv.seller_gstin) == ("Invoice", "DEMOR0000001", "31-08-2026", SUPPLIER)
    assert inv.invoice_total == "94.40"  # the last sum of the bare "Total" row, so the check screen can compare the lines
    assert [(x.description, x.hsn, x.taxable_value, x.gst_rate, x.igst) for x in inv.lines] == [
        ("Collection Fee", "998599", "10.00", "18.0", "1.80"),
        ("Customer Add-ons Amount Recovery", "998599", "20.00", "18.0", "3.60"),
        ("Fixed Fee", "998599", "50.00", "18.0", "9.00")]


def test_a_credit_note_is_read_as_one_with_its_number_and_the_invoice_it_is_against():
    right = [(350, 616, "Credit Note Date: 31-08-2026"), (350, 604, "Credit Note #:"), (350, 592, "DEMOC0000001"),
             (350, 580, "Original Invoice #:"), (350, 568, "DEMOR0000001"), (350, 556, "Particulars: others")]
    lines = [*row(466, "Fixed Fee", "24.00", "4.32", "28.32"), (203, 452, "Total"), (243, 452, "24.00"), (430, 452, "4.32"), (537, 452, "28.32")]
    (inv,) = read(letterhead("CREDIT NOTE") + buyer(right) + heading() + lines)
    assert (inv.doc_type, inv.doc_number, inv.original_number) == ("Credit note", "DEMOC0000001", "DEMOR0000001")
    assert [(x.taxable_value, x.gst_rate, x.igst) for x in inv.lines] == [("24.00", "18.0", "4.32")]
    assert inv.invoice_total == "28.32"


def test_a_total_row_without_the_total_beside_its_value_and_tax_gives_no_invoice_total():
    right = [(350, 616, "Invoice Date: 31-08-2026"), (350, 604, "Invoice #: DEMOR0000003")]
    lines = [*row(466, "Fixed Fee", "50.00", "9.00", "59.00"), (203, 452, "Total"), (243, 452, "50.00"), (430, 452, "9.00")]
    (inv,) = read(letterhead("Commission/Tax Invoice") + buyer(right) + heading() + lines)
    assert inv.invoice_total is None  # the tax alone is never taken for the bill's total


def test_a_title_further_down_counts_only_alone_on_its_row_and_above_the_buyer():
    right = [(350, 616, "Invoice Date: 31-08-2026"), (350, 604, "Invoice #: DEMOR0000002")]
    body = heading() + row(466, "Fixed Fee", "50.00", "9.00", "59.00")
    (inv,) = read(letterhead("Fees and charges") + buyer(right) + body)  # no title on the page: not guessed
    assert inv.doc_type is None
    words = [(x, y, t) for x, y, t in letterhead("Commission/Tax Invoice") if t != "Commission/Tax Invoice"]
    (inv,) = read(words + buyer(right) + [(42, 532, "Credit Note")] + body)  # under the buyer's block: not the title
    assert inv.doc_type is None
