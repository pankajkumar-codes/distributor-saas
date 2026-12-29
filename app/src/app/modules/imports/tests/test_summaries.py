"""A marketplace's own GSTR-1 summary (#910): read for its totals, its GSTIN and its corrections, never as sales. Synthetic
workbooks with the real sheet and column names; every figure and number is made up."""

import io
import zipfile
from datetime import date
from decimal import Decimal

import openpyxl
import pytest

from app.modules.imports import summaries
from app.modules.imports.bundle import BundleFile, classify
from app.modules.imports.parsing import FileRejected
from app.modules.imports.side_files import recognise

OWN, OTHER = "19AAAAA0000A1Z5", "29AAAAA0000A1Z4"
FLIPKART_GSTIN, AMAZON_GSTIN = "19BBBBB0000B1C5", "19CCCCC0000C1C5"
GSTR8 = ["GSTIN", "Seller ID issued by Flipkart.Com", "GSTIN of Flipkart.Com", "Net Taxable Value", "TCS %",
         "IGST Amount Rs.", "CGST Amount Rs.", "SGST Amount Rs."]
SERIES = ["GSTIN", "Invoice Series From", "Invoice Series \nTo", "Total Number of Invoices"]
AMENDED = ["GSTIN", "Aggregate Taxable Value Rs.", "IGST %", "Amended Period"]


def workbook(**sheets) -> bytes:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name.replace("__", " ").replace("OO", "(").replace("CC", ")"))
        for r in rows:
            ws.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def flipkart(*rows, series=(), amended=()) -> bytes:
    return workbook(**{"Help": [["Report for GSTR-1 and GSTR-8 Return Filing"]],
                       "Section 13 in GSTR-1": [SERIES, *series], "Section 3 in GSTR-8": [GSTR8, *rows],
                       "Section 10A(1) in GSTR-1": [["GSTIN", "Taxable Value Rs.", "Amended Period"]],
                       "Section 10B(1) in GSTR-1": [AMENDED, *amended]})


def sold(taxable="231.35999999999999", igst="21.650000000000013", cgst="9.99", gstin=OWN):
    return [gstin, "x", FLIPKART_GSTIN, taxable, "0.5", igst, cgst, cgst]


def amazon(own=OWN, units=("PCS", "PCS"), b2b=(["10AAAAA0000A1Z9", "IN-1", AMAZON_GSTIN],), notes=None) -> bytes:
    """`notes` are the rows of the B2B CN sheet, which is left out when None."""
    cn = {} if notes is None else {"B2B CN (cdnr)": [["Summary For CDNR"], ["GSTIN/UIN of Recipient", "Note Number"], *notes]}
    return workbook(**cn, **{
        "GSTIN": [["Merchant GSTIN"], [own], ["This report pools together information"]],
        "B2B": [["Summary For B2B"], ["GSTIN/UIN of Recipient", "Invoice Number", "E-Commerce GSTIN"], *b2b],
        "B2C Small": [["Summary For B2CS"], ["Type", "Place Of Supply", "E-Commerce GSTIN"], ["E", "23-MP", AMAZON_GSTIN]],
        "HSN Summary": [["Summary for HSN"], ["HSN", "UQC", "Total Value", "Taxable Value", "Integrated Tax Amount", "Central Tax Amount",
                                              "State/UT Tax Amount"],
                        ["95030030", units[0], "299.0", "253.39", "45.61", "0.0", "0.0"],
                        ["84145190", units[1], "1393.0", "1180.48", "182.16000000000003", "15.18", "15.180000000000001"]]})


def read(name, data, own=OWN):
    return summaries.parse(summaries.find(name, data), own)


def test_flipkarts_totals_gstin_series_and_corrections():
    s = read("Flipkart - GSTR return report - Aug 1 2026 To Aug 31 2026.xlsx", flipkart(
        sold(), series=[[OWN, "AB1", "AB9", "9"], [OWN, "CD1", "CD1", "1"]],
        amended=[[OWN, "50", "18", "July 2026"], [OTHER, "50", "18", "June 2026"]]))
    assert (s.marketplace, s.period) == ("flipkart", (date(2026, 8, 1), date(2026, 8, 31)))
    assert (s.taxable_value, s.igst, s.cgst, s.sgst) == tuple(map(Decimal, ("231.36", "21.65", "9.99", "9.99")))
    assert (s.operator_gstin, s.series_numbers) == (FLIPKART_GSTIN, ("AB1", "AB9", "CD1"))
    assert (s.amended_rows, s.amended_periods) == (1, "July 2026")


def test_amazons_totals_come_from_its_hsn_summary_and_the_zip_is_read_too():
    book, out = amazon(), io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("GSTR1-JULY-SEPTEMBER-2026-A1-X.xlsx", book)
    for name, data in (("GSTR1-JULY-SEPTEMBER-2026-A1-X.xlsx", book), ("download.zip", out.getvalue())):
        s = read(name, data)
        assert (s.taxable_value, s.igst, s.cgst, s.sgst) == tuple(map(Decimal, ("1433.87", "227.77", "15.18", "15.18")))
        assert (s.operator_gstin, s.period) == (AMAZON_GSTIN, (date(2026, 7, 1), date(2026, 9, 30)))


@pytest.mark.parametrize(("units", "unit"), [
    (("PCS", "PCS"), "PCS"), (("PCS-PIECES", "pcs"), "PCS"), (("PCS", "KGS"), None), (("PCS", None), None), ((None, None), None),
    (("1", "1"), None),
])
def test_amazons_unit_is_kept_only_when_every_row_states_the_same_one(units, unit):  # #934
    assert read("a.xlsx", amazon(units=units)).unit == unit
    assert read("f.xlsx", flipkart(sold())).unit is None  # Flipkart's report states none


@pytest.mark.parametrize(("b2b", "notes", "none"), [
    ((), (), True), ((["10AAAAA0000A1Z9", "IN-1", ""],), (), False), ((), (["10AAAAA0000A1Z9", "CN-1"],), False),
    ((), None, None),  # a sheet that isn't there proves nothing
])
def test_amazons_workbook_says_there_were_no_business_sales_only_when_both_sheets_are_there_and_empty(b2b, notes, none):  # #943
    assert read("a.xlsx", amazon(b2b=b2b, notes=notes)).no_b2b is none
    assert read("f.xlsx", flipkart(sold())).no_b2b is None


@pytest.mark.parametrize(("name", "period"), [
    ("GST_Ready-to-File_GSTR-1_Monthly_November_2026.zip", (date(2026, 11, 1), date(2026, 11, 30))),
    ("GSTR return report - Dec 1 2026 To Dec 31 2026.xlsx", (date(2026, 12, 1), date(2026, 12, 31))),
    ("GSTR-1_Quarterly_July-September_2026.zip", (date(2026, 7, 1), date(2026, 9, 30))),
    ("report Feb 2028.xlsx", (date(2028, 2, 1), date(2028, 2, 29))),
    ("report - Aug 1 2026 To Aug 20 2026.xlsx", None),  # part of a month can't be compared with a month
    ("report - Aug 5 2026.xlsx", None),
    ("Flipkart-GSTRReturnReport.xlsx", None),
    ("summary 2026.xlsx", None),
])
def test_the_month_comes_from_the_files_name_or_not_at_all(name, period):
    assert summaries.period_in(name) == period


def test_a_file_about_another_gstin_is_refused_and_one_with_no_sales_is_zero():
    for name, data in (("f.xlsx", flipkart(sold(gstin=OTHER))), ("a.xlsx", amazon(OTHER))):
        with pytest.raises(summaries.OtherGstin):
            read(name, data)
    s = read("f.xlsx", flipkart())
    assert (s.taxable_value, s.operator_gstin, s.period) == (Decimal("0.00"), None, None)
    tiny = read("f.xlsx", flipkart(sold("-1.4210854715202004E-14", "0.0", "0.0")))
    assert str(tiny.taxable_value) == "0.00"


def test_a_changed_layout_is_refused_and_a_sales_report_is_not_a_summary():
    book = workbook(**{"Section 3 in GSTR-8": [["GSTIN", "Net"], [OWN, "1"]]})
    with pytest.raises(FileRejected):
        read("f.xlsx", book)
    assert summaries.find("s.xlsx", workbook(**{"Sales Report": [["a"]]})) is None
    assert summaries.find("s.xlsx", b"no") is None and summaries.find("s.zip", b"no") is None


def test_a_zip_of_reports_sends_each_summary_to_its_marketplaces_card():
    files = [BundleFile(n, f"{n}.xlsx", d, len(d)) for n, d in enumerate((flipkart(sold()), amazon()), 1)]
    assert [(o.section, o.state) for o in classify(files)] == [("flipkart", "used"), ("amazon", "used")]


def test_a_stock_transfer_report_is_named_from_its_header():  # #911
    csv = b"GSTIN of Supplier,Transaction Type,Invoice Number,Taxable Value,GSTIN of Receiver\n"
    assert recognise("stock.csv", csv) == "stock_transfer_report"
    assert recognise("stock.csv", b"Ship_From_GSTIN,Ship_To_GSTIN\n1,2\n") == "stock_transfer_report"
    assert recognise("stock.xlsx", workbook(Sheet1=[["Gstin Of Supplier", "Gstin Of Receiver"]])) == "stock_transfer_report"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("STR-JULY-2026.csv", csv)
    assert recognise("stock.zip", out.getvalue()) == "stock_transfer_report"
    # Amazon's B2B sales report has the seller's and the customer's GSTIN: that is a sale, not a transfer.
    assert recognise("b2b.csv", b"Seller Gstin,Invoice Number,Customer Bill To Gstid\n") is None


# -- The months a sales report covers (#925) ---------------------------------------------------------------------------

@pytest.mark.parametrize("names, months", [
    (("Flipkart-Sales Report - Sep 1 2026 To Sep 30 2026.xlsx",), ["2026-09"]),
    (("MTR_B2C-JULY-2026-A1B2.csv", "b2cReport_July_2026.zip"), ["2026-07"]),
    (("tcs_sales.xlsx", "Meesho - gst_1234567_8_2026.zip"), ["2026-08"]),
    (("GSTR1-JULY-SEPTEMBER-2026-A1B2.xlsx",), ["2026-07", "2026-08", "2026-09"]),
    (("tcs_sales.xlsx", "gst_1234567_13_2026.zip"), []),
    (("report.xlsx", ""), []),
])
def test_the_months_in_a_marketplaces_file_name(names, months):
    assert summaries.months_in(*names) == months


def test_a_files_months_are_its_names_unless_its_rows_say_otherwise_and_an_own_file_keeps_its_dates():
    from types import SimpleNamespace as NS

    from app.modules.imports.reading import _months

    def result(*days):
        return NS(rows=[NS(normalized={"d": date(2026, *d)}) for d in days])
    aug = "Flipkart - Sales Report - Aug 1 2026 To Aug 31 2026.xlsx"
    assert _months("flipkart", "d", result((7, 31), (8, 2)), aug) == ["2026-08"]  # one July date doesn't stand for July's report
    assert _months("flipkart", "d", result(), aug) == ["2026-08"]  # a month with no sales is still a month that is in
    assert _months("flipkart", "d", result((9, 1)), aug) == ["2026-09"]  # renamed by hand: the rows win
    assert _months("flipkart", "d", result((9, 1)), "sales.xlsx") == ["2026-09"]
    assert _months("own_invoices", "d", result((7, 5)), "August 2026.xlsx") == ["2026-07"]
