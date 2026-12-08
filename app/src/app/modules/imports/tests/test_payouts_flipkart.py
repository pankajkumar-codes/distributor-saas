"""Flipkart "Settled transactions" reader (#650). The workbook is built here in the layout of the real files (the 16
sheets, two header rows on Orders), with made-up orders, NEFT ids and amounts: no real row is in the repo. Amounts are
written as numbers, as Flipkart writes them."""

import io
import zipfile
from decimal import Decimal

import openpyxl
import pytest

from app.modules.imports import payouts_flipkart as f
from app.modules.imports.payouts_meesho import Refused

LIMITS = {"max_lines": 1000, "max_entries": 5, "max_inflate_bytes": 50 * 1024 * 1024}


def col(letter: str) -> int:
    return f.PARTS[letter]


def line(item="300000000000000001", order="OD100000000000000001", neft="NEFT-A", paid="2026-08-05",
         sale=500.0, refund=0.0, **letters) -> list:
    """One Orders row. Fee, TCS, TDS and GST on the fee are made up; Taxes is their sum and the settlement the sum of
    J to R unless `taxes` or `final` is given."""
    row: list = [""] * len(f.COLUMNS)
    parts = {"J": sale, "R": refund, "N": -60.0, "AK": -2.12, "AL": -0.42, "AM": -10.8, **letters}
    for letter, value in parts.items():
        if letter not in ("final", "taxes"):
            row[col(letter)] = value
    taxes = sum((Decimal(str(parts[k])) for k in ("AK", "AL", "AM")), Decimal())
    row[f.TAXES] = parts.get("taxes", float(taxes))
    settlement = sum((Decimal(str(v)) for k, v in parts.items() if k not in ("AK", "AL", "AM", "final", "taxes")),
                     Decimal()) + taxes
    row[f.SETTLEMENT] = parts.get("final", float(settlement))
    row[f.NEFT], row[f.NEFT_TYPE], row[f.PAYMENT_DATE] = neft, "Postpaid", paid
    row[f.ORDER], row[f.ITEM] = order, item
    row[f.ORDER_DATE], row[f.DISPATCH_DATE], row[f.FULFILMENT] = "2026-07-28", "2026-07-29", "seller_easy_ship"
    row[f.SKU], row[f.QUANTITY], row[f.GST_RATE] = "SKU-1", 1.0, 18.0
    row[f.RETURN_TYPE], row[f.RETURN_STATUS] = "NA", "NA"
    row[f.COLUMNS.index("Product Sub Category")] = "Made-up category"
    return row


def workbook(rows=(), *, columns=f.COLUMNS, sheets=f.SHEETS, ads_rows=(), formula_rows=0) -> bytes:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name in sheets:
        ws = wb.create_sheet(name)
        if name == f.ORDER_SHEET:
            ws.append(list(f.GROUPS))
            ws.append(list(columns))
            for r in rows:
                ws.append(list(r))
            for _ in range(formula_rows):  # Flipkart's leftover cells at the far right of an otherwise empty row
                ws.append([""] * f.COLUMNS.index("Sale Amount") + ["x", "x", "x"])
        elif name == "Summary of report":
            ws.append(["", "Settlement Report Summary"])
            ws.append(["", "Payment Duration", "2026-08-01 - 2026-08-31"])
        elif name == "Report Help":
            ws.append(["Help"])
        else:
            ws.append(["Payment Details"])
            ws.append(["NEFT ID", "Payment Date", "Settlement Value (Rs.)"])
            for r in ads_rows if name == "Ads" else ():
                ws.append(list(r))
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def zipped(content: bytes, name="settled.xlsx"):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(name, content)
    return out.getvalue()


def parse(content, name="settled.xlsx"):
    return f.parse(content, name, **LIMITS)


def test_the_parts_are_j_to_r_with_taxes_split_into_its_three_parts():
    assert sorted(f.PARTS) == ["AK", "AL", "AM", "J", "K", "L", "M", "N", "P", "Q", "R"]
    assert f.COLUMNS[f.PARTS["J"]] == "Sale Amount (Rs.)" and f.COLUMNS[f.PARTS["R"]] == "Refund (Rs.)"
    assert [f.COLUMNS[f.PARTS[k]] for k in ("AK", "AL", "AM")] == ["TCS (Rs.)", "TDS (Rs.)", "GST on MP Fees (Rs.)"]
    assert "O" not in f.PARTS  # Taxes is checked against its parts, never added twice
    assert len(f.COLUMNS) == len(f.GROUPS) == 76


def test_lines_are_read_as_exact_decimals_from_the_workbook_or_a_zip():
    book = workbook([line(), line(item="300000000000000002", neft="NEFT-B", paid="2026-08-20", sale=0.0,
                                  refund=-500.0, K=12.34)])
    for content, name in ((book, "settled.xlsx"), (zipped(book), "settled.zip")):
        got = parse(content, name)
        assert [ln.hold for ln in got.lines] == [None, None]
        first, second = got.lines
        assert first.row == 3 and first.sub_order == "300000000000000001" and first.order_id == "OD100000000000000001"
        assert first.transaction_id == "NEFT-A" and first.price_type == "Postpaid"
        assert first.sale_amount == Decimal("500") and first.tcs == Decimal("-2.12") and first.tds == Decimal("-0.42")
        assert first.fees == Decimal("-70.8")  # the fee and the GST on it
        assert first.final_settlement == Decimal("426.66") and first.parts["AM"] == "-10.80"
        assert first.status is None and first.reasons == {}  # Flipkart's "NA" is no value
        assert second.return_amount == Decimal("-500") and second.fees == Decimal("-58.46")
        assert got.period_from.isoformat() == "2026-08-05" and got.period_to.isoformat() == "2026-08-20"


def test_a_returned_item_keeps_its_return_type():
    row = line(refund=-500.0)
    row[f.RETURN_TYPE], row[f.RETURN_STATUS] = "Logistics Return", "Product Delivered"
    ln = parse(workbook([row])).lines[0]
    assert ln.status == "Product Delivered" and ln.reasons == {"Return Type": "Logistics Return"}


def test_a_zero_payment_advice_is_a_line_like_any_other():
    ln = parse(workbook([line(neft="ZERO_PAYMENT_ADVICE", sale=0.0, N=0.0, AK=0.0, AL=0.0, AM=0.0)])).lines[0]
    assert ln.hold is None and ln.transaction_id == "ZERO_PAYMENT_ADVICE" and ln.final_settlement == Decimal()


def test_rows_with_only_leftover_formula_cells_are_skipped():
    got = parse(workbook([line()], formula_rows=2))
    assert len(got.lines) == 1


def test_lines_that_dont_add_up_are_held():
    got = parse(workbook([line(final=999.0), line(item="300000000000000002", taxes=-1.0)]))
    assert [ln.hold for ln in got.lines] == ["parts_dont_add_up", "parts_dont_add_up"]


@pytest.mark.parametrize(("change", "hold"), [
    ({"item": "ABC"}, "no_sub_order"), ({"order": "12345"}, "no_sub_order"), ({"neft": ""}, "no_transaction"),
    ({"paid": ""}, "no_payment_date"), ({"paid": "5 Aug"}, "bad_date"), ({"final": ""}, "no_settlement"),
])
def test_lines_missing_what_identifies_them_are_held(change, hold):
    assert parse(workbook([line(**change)])).lines[0].hold == hold


def test_an_amount_that_is_not_a_number_holds_the_line():
    row = line()
    row[col("N")] = "sixty"
    assert parse(workbook([row])).lines[0].hold == "bad_amount"


def test_the_same_item_twice_in_one_payment_holds_both():
    got = parse(workbook([line(), line()]))
    assert [ln.hold for ln in got.lines] == ["same_line_twice", "same_line_twice"]
    other_payment = parse(workbook([line(), line(neft="NEFT-B")]))
    assert [ln.hold for ln in other_payment.lines] == [None, None]


def test_other_sheets_are_only_counted():
    got = parse(workbook([line()], ads_rows=[["NEFT-A", "2026-08-05", -100.0]]))
    assert got.other_counts == {"Ads": 1}
    assert got.lines[0].final_settlement == Decimal("426.66")  # the ads charge is not in any line


def test_an_empty_month_has_no_lines():
    got = parse(workbook())
    assert got.lines == [] and got.period_from is None and got.other_counts == {}


@pytest.mark.parametrize(("content", "name", "code"), [
    (b"x", "settled.csv", "file_type"),
    (b"not a zip", "settled.zip", "bad_zip"),
    (b"not a workbook", "settled.xlsx", "not_flipkart_settlement"),
])
def test_files_that_are_not_the_report_are_refused(content, name, code):
    with pytest.raises(Refused) as refused:
        parse(content, name)
    assert refused.value.code == code


def test_a_changed_layout_is_refused():
    renamed = list(f.COLUMNS)
    renamed[f.TAXES] = "Taxes"
    moved = list(f.COLUMNS) + ["New column"]
    for book in (workbook([line()], columns=renamed), workbook([line()], columns=moved),
                 workbook([line()], sheets=f.SHEETS[:-1])):
        with pytest.raises(Refused) as refused:
            parse(book)
        assert refused.value.code == "layout_changed"


def test_a_file_over_the_line_cap_is_refused_not_cut_short():
    rows = [line(item=f"3000000000000000{i:02d}") for i in range(3)]
    with pytest.raises(Refused) as refused:
        f.parse(workbook(rows), "settled.xlsx", **{**LIMITS, "max_lines": 2})
    assert refused.value.code == "too_many_lines"
