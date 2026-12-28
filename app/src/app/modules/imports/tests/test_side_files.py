"""Side files a marketplace gives beside its sales report are named for what they are (#853). Synthetic files with the
real sheet and file names only; no real file is committed."""

import io
import zipfile

import openpyxl

from app.modules.imports.side_files import recognise


def book(*sheets: str) -> bytes:
    wb = openpyxl.Workbook()
    wb.active.title = sheets[0]
    for name in sheets[1:]:
        wb.create_sheet(name)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def zipped(**files: bytes) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in files.items():
            z.writestr(name.replace("__", "/").replace("_dot_", "."), data)
    return out.getvalue()


def test_gstr1_summaries_from_amazon_and_flipkart():
    amazon = book("GSTIN", "B2B", "B2C Large", "B2C Small", "HSN Summary")
    assert recognise("GSTR1-NOVEMBER-2026.xlsx", amazon) == "gstr1_summary"
    assert recognise("Ready.zip", zipped(**{"GSTR1-NOVEMBER-2026-X_dot_xlsx": amazon})) == "gstr1_summary"
    flipkart = book("Help", "Section 7(A)(2) in GSTR-1", "Section 7(B)(2) in GSTR-1")
    assert recognise("Flipkart-GSTRReturnReport.xlsx", flipkart) == "gstr1_summary"


def test_fee_reports_order_invoice_lists_and_zips_of_invoice_pdfs():
    assert recognise("x.xlsx", book("Report Help", "Commission Invoice Transactions")) == "fee_report"
    assert recognise("Meesho-commission_invoice_backup_1_11_2026.zip", zipped(forward_dot_xlsx=book("1"))) == "fee_report"
    assert recognise("x.xlsx", book("Invoice_Info")) == "order_invoices_list"
    pdfs = zipped(a_dot_pdf=b"%PDF-1.4", b_dot_pdf=b"%PDF-1.4", Tax_invoice_details_dot_xlsx=book("Invoice_Info"))
    assert recognise("TAX_INVOICE.zip", pdfs) == "invoice_pdfs_zip"


def test_a_real_report_or_an_unknown_file_is_not_recognised():
    assert recognise("Sales Report.xlsx", book("Sales Report", "Cash Back Report")) is None
    assert recognise("x.zip", zipped(a_dot_csv=b"a,b")) is None
    assert recognise("x.zip", b"not a zip") is None
    assert recognise("x.xlsx", b"not a workbook") is None
    assert recognise("x.csv", b"a,b") is None
