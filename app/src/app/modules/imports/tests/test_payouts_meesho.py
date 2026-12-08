"""Meesho "Payments to date" reader (#647). The workbook is built here in the layout of the real files (sheet names,
three header rows, the letter row), with made-up sub-orders, transactions and amounts: no real row is in the repo."""

import io
import zipfile
from decimal import Decimal

import openpyxl
import pytest

from app.modules.imports import payouts_meesho as m

LIMITS = {"max_lines": 1000, "max_entries": 5, "max_inflate_bytes": 50 * 1024 * 1024}


def line(sub="111111111111111111_1", txn="TXN-A", paid="2026-08-05", sale="500.00", ret="", status="Delivered",
         **letters) -> list[str]:
    """One Order Payments row. Shipping, commission, TCS and TDS are made up; the settlement is their sum unless
    `final` is given."""
    row = [""] * len(m.COLUMNS)
    parts = {"B": sale, "C": ret, "G": "-60.00", "I": "-70.00", "Q": "-2.12", "T": "-0.42", **letters}
    for letter, value in parts.items():
        if letter != "final":
            row[m.PARTS[letter]] = value
    total = sum((Decimal(v) for k, v in parts.items() if k != "final" and v), Decimal(0))
    row[m.FINAL] = parts.get("final", str(total))
    row[m.SUB_ORDER], row[m.TRANSACTION], row[m.PAYMENT_DATE] = sub, txn, paid
    row[m.ORDER_DATE], row[m.DISPATCH_DATE], row[m.STATUS] = "2026-07-28 10:11:12", "2026-07-29", status
    row[m.GST_PCT], row[m.QUANTITY], row[m.SKU], row[m.PRICE_TYPE] = "18", "1", "SKU-1", "PREMIUM_RETURN"
    row[m.COLUMNS.index("Product Name")] = "Made-up product"
    row[m.COLUMNS.index("TDS Rate %")] = "0.1"
    return row


def workbook(rows=(), *, columns=m.COLUMNS, letters=m.LETTERS, sheets=m.SHEETS, ads_rows=()) -> bytes:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name in sheets:
        ws = wb.create_sheet(name)
        if name == m.ORDER_SHEET:
            ws.append(list(m.GROUPS))
            ws.append(list(columns))
            ws.append(list(letters))
            for r in rows or [[m.NO_DATA]]:
                ws.append(list(r))
        elif name == "Disclaimer":
            ws.append(["The amounts provided here are estimated figures which are subject to change"])
        else:
            ws.append([name])
            ws.append(["Heading"] * 4)
            if m.OTHER_SHEETS.get(name) == "letters":
                ws.append(["", "", "", "A", "B", "(A + B)"])
            for r in ads_rows if name == "Ads Cost" else [[m.NO_DATA]]:
                ws.append(list(r))
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def zipped(content: bytes, name="1_SP_ORDER_ADS_REFERRAL_PAYMENT_FILE_PREVIOUS_PAYMENT_2026-08-01_2026-08-31.xlsx"):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(name, content)
    return out.getvalue()


def parse(content, name="pay.zip"):
    return m.parse(content, name, **LIMITS)


def test_the_parts_are_meeshos_own_formula():
    assert list(m.PARTS) == ["B", "C", "G", "H", "I", "L", "Q", "R", "S", "T", "U", "V", "W", "Y", "AA", "AD", "AF",
                             "AX"]
    assert m.COLUMNS.count("Fixed Fee (Incl. GST)") == 2  # why the reader goes by position and letter, not name
    assert m.PARTS["AD"] != m.COLUMNS.index("Fixed Fee (Incl. GST)") + 8  # the second Fixed Fee (AC) is not a part


def test_lines_are_read_as_exact_decimals_from_a_zip_or_the_workbook():
    book = workbook([line(), line(sub="222222222222222222_1", txn="TXN-B", paid="2026-08-20", sale="", ret="-500.00",
                              status="Return", H="-80.00")])
    for got in (parse(zipped(book)), parse(book, "pay.xlsx")):
        assert [ln.hold for ln in got.lines] == [None, None]
        a, b = got.lines
        assert (a.row, a.sub_order, a.transaction_id, str(a.payment_date)) == (4, "111111111111111111_1", "TXN-A",
                                                                              "2026-08-05")
        assert (a.sale_amount, a.tcs, a.tds, a.final_settlement) == (Decimal("500.00"), Decimal("-2.12"),
                                                                     Decimal("-0.42"), Decimal("367.46"))
        assert a.fees == Decimal("-130.00") and a.parts["G"] == "-60.00" and a.parts["AX"] == "0.00"
        assert (b.return_amount, b.fees, b.status) == (Decimal("-500.00"), Decimal("-210.00"), "Return")
        assert (str(got.period_from), str(got.period_to), got.other_counts) == ("2026-08-05", "2026-08-20", {})
        assert str(a.order_date) == "2026-07-28"


def test_a_line_that_does_not_add_up_is_held_not_dropped():
    bad = line(sub="333333333333333333_1")
    bad[m.PARTS["B"]] = "abc"
    got = parse(zipped(workbook([line(final="999.00"), bad])))
    assert [ln.hold for ln in got.lines] == ["parts_dont_add_up", "bad_amount"]


def test_missing_keys_and_bad_dates_are_held():
    rows = [line(sub=""), line(txn=""), line(paid=""), line(paid="05/08/2026")]
    assert [ln.hold for ln in parse(zipped(workbook(rows))).lines] == ["no_sub_order", "no_transaction",
                                                                       "no_payment_date", "bad_date"]


def test_the_same_sub_order_twice_in_one_payment_is_held_but_a_later_payment_is_a_new_line():
    rows = [line(), line(), line(txn="TXN-LATER", sale="", ret="-500.00", status="Return")]
    assert [ln.hold for ln in parse(zipped(workbook(rows))).lines] == ["same_line_twice", "same_line_twice", None]


def test_a_month_with_no_payments_reads_as_empty():
    got = parse(zipped(workbook()))
    assert (got.lines, got.period_from, got.other_counts) == ([], None, {})


def test_rows_on_the_sheets_not_read_yet_are_counted():
    got = parse(zipped(workbook([line()], ads_rows=[["Aug", "2026-08-02", "C1", "10", "0", "10", "1.8", "11.8"]])))
    assert got.other_counts == {"Ads Cost": 1}


@pytest.mark.parametrize("change", [
    {"columns": m.COLUMNS[:-1] + ("Something else",)},
    {"letters": m.LETTERS[:13] + ("(B + C)",) + m.LETTERS[14:]},
    {"sheets": m.SHEETS[:-1]},
    {"sheets": tuple(reversed(m.SHEETS))},
])
def test_any_other_layout_is_refused_whole(change):
    with pytest.raises(m.Refused) as refused:
        parse(zipped(workbook([line()], **change)))
    assert refused.value.code == "layout_changed"


def test_a_column_added_at_the_end_is_refused():
    with pytest.raises(m.Refused) as refused:
        parse(zipped(workbook([line()], columns=m.COLUMNS + ("New column",), letters=m.LETTERS + ("Z",))))
    assert refused.value.code == "layout_changed"


def test_other_files_are_refused():
    for content, name, code in [(b"x", "pay.pdf", "file_type"), (b"not a zip", "pay.zip", "bad_zip"),
                                (zipped(b"a") + b"", "pay.zip", "not_meesho_payments")]:
        with pytest.raises(m.Refused) as refused:
            parse(content, name)
        assert refused.value.code == code
    two = io.BytesIO()
    with zipfile.ZipFile(two, "w") as z:
        z.writestr("a.xlsx", workbook())
        z.writestr("b.xlsx", workbook())
    with pytest.raises(m.Refused) as refused:
        parse(two.getvalue())
    assert refused.value.code == "bad_zip"


def test_too_many_lines_is_refused_not_cut_short():
    with pytest.raises(m.Refused) as refused:
        m.parse(zipped(workbook([line(), line(txn="TXN-2")])), "p.zip", **{**LIMITS, "max_lines": 1})
    assert refused.value.code == "too_many_lines"
