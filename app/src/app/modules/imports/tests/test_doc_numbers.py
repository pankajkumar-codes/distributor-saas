"""Meesho's invoice list (#903): Tax_invoice_details.xlsx, sheet Invoice_Info, on its own or inside the TAX_INVOICE zip.
Synthetic workbooks with the real sheet name and header only; the sub-orders and numbers are made up."""

import io
import zipfile
from datetime import date

import openpyxl
import pytest

from app.modules.imports import doc_numbers
from app.modules.imports.parsing import FileRejected

HEADER = ("Type", "Order Date", "Suborder No.", "Product Description", "HSN", "Invoice No.")


def workbook(*rows, sheet="Invoice_Info", header=HEADER) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet
    ws.append(header)
    for r in rows:
        ws.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def zipped(**files: bytes) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return out.getvalue()


ROWS = (("INVOICE", "2026-11-19 22:20:39", "900000000000000009_1", "Toy", "950300", "abcde27124"),
        ("INVOICE", "2026-11-02 19:31:49", "900000000000000001_1", "Toy", "950300", "abcde27115"),
        ("CREDIT NOTE", "2026-11-02 19:31:49", "900000000000000001_1", "Toy", "950300", "abcde27C39"))


def test_the_list_is_found_on_its_own_and_inside_the_tax_invoice_zip_beside_the_pdfs():
    book = workbook(*ROWS)
    assert doc_numbers.find("Tax_invoice_details.xlsx", book) == book
    tax_invoice = zipped(**{"abcde27115.pdf": b"%PDF-1.4", "abcde27C39.pdf": b"%PDF-1.4", "Tax_invoice_details.xlsx": book})
    assert doc_numbers.find("Meesho-1_2026-11-01_2026-11-30_TAX_INVOICE.zip", tax_invoice) == book


def test_other_files_are_not_the_list():
    assert doc_numbers.find("tcs_sales.xlsx", workbook(sheet="tcs_sales")) is None
    assert doc_numbers.find("fees.zip", zipped(**{"MLI_fee.pdf": b"%PDF-1.4"})) is None
    assert doc_numbers.find("x.zip", b"not a zip") is None
    assert doc_numbers.find("x.csv", b"a,b") is None


def test_each_invoice_and_credit_note_is_read_with_its_sub_order_and_order_date():
    parsed = doc_numbers.parse(workbook(*ROWS))
    assert parsed.left_out == 0
    assert [(d.row_number, d.doc_kind, d.sub_order, d.doc_number, d.order_date) for d in parsed.numbers] == [
        (2, "invoice", "900000000000000009_1", "abcde27124", date(2026, 11, 19)),
        (3, "invoice", "900000000000000001_1", "abcde27115", date(2026, 11, 2)),
        (4, "credit_note", "900000000000000001_1", "abcde27C39", date(2026, 11, 2)),
    ]


def test_a_row_table_13_cannot_hold_is_left_out_and_counted_never_guessed():
    parsed = doc_numbers.parse(workbook(
        ("INVOICE", "2026-11-02", "", "Toy", "950300", "abcde27115"),  # no sub-order
        ("REFUND", "2026-11-02", "900000000000000001_1", "Toy", "950300", "abcde27116"),  # unknown type
        ("INVOICE", "2026-11-02", "900000000000000002_1", "Toy", "950300", "abcde27117 ##"),  # not a Table 13 number
        ("INVOICE", "2026-11-03", "900000000000000003_1", "Toy", "950300", "abcde27118"),
    ))
    assert parsed.left_out == 3 and [d.doc_number for d in parsed.numbers] == ["abcde27118"]


def test_a_discount_credit_note_is_kept_as_its_own_kind_not_mixed_into_the_c_series():
    parsed = doc_numbers.parse(workbook(("CREDIT_DISCOUNT", "2026-07-03", "900000000000000001_1", "Toy", "950300", "abcde27CM1")))
    assert [(d.doc_kind, d.doc_number) for d in parsed.numbers] == [("credit_discount", "abcde27CM1")]


def test_a_sheet_without_meeshos_columns_is_refused():
    with pytest.raises(FileRejected):
        doc_numbers.parse(workbook(("x",), header=("Type", "Something else")))
