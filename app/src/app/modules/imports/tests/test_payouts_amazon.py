"""Amazon Date Range "Transaction" report reader (#678). The CSV is built here in the layout of the real files (the 13
explanation lines, the 29 columns), with made-up orders, settlements and amounts: no real row is in the repo."""

import csv
import io
import zipfile
from decimal import Decimal

import pytest

from app.modules.imports import payouts_amazon as a
from app.modules.imports.payouts_meesho import Refused

LIMITS = {"max_lines": 1000, "max_entries": 5, "max_inflate_bytes": 50 * 1024 * 1024}
ZERO = dict.fromkeys(a.PARTS, "0")


def row(kind="Order", order="111-1111111-1111111", posted="11 Oct 2026 7:11:14 am UTC", settlement="20000000001",
        sku="SKU-1", description="Made-up product", total=None, **amounts) -> list[str]:
    """One Transaction row; amounts by column name, the total their sum unless given."""
    values = {**ZERO, **amounts}
    if total is None:
        total = str(sum((Decimal(v) for v in values.values()), Decimal()))
    cells = {"date/time": posted, "settlement id": settlement, "type": kind, "order id": order, "Sku": sku,
             "description": description, "quantity": "1" if kind in a.ORDER_ROWS else "", "marketplace": "amazon.in",
             "account type": "Electronic Transactions (Credit Card/Net Banking/GC)", "fulfillment": "Merchant",
             "order city": "MADE-UP CITY", "order state": "MADE-UP STATE", "order postal": "999999", **values,
             "total": total, "Transaction Status": "Released", "Transaction Release Date": "23 Oct 2026 9:30:54 pm UTC"}
    return [cells[c] for c in a.COLUMNS]


SALE = {"product sales": "168.64", "Total sales tax liable(GST before adjusting TCS)": "30.36", "TCS-IGST": "-0.84",
        "other transaction fees": "-2.36"}


def report(rows=(), *, preamble=a.PREAMBLE, columns=a.COLUMNS) -> bytes:
    out = io.StringIO()
    w = csv.writer(out, quoting=csv.QUOTE_ALL)
    for line in preamble:
        w.writerow([line])
    w.writerow(columns)
    for r in rows:
        w.writerow(r)
    out.write("\n")
    return out.getvalue().encode("utf-8")


def parse(content, name="2026OctMonthlyUnifiedTransaction.csv"):
    return a.parse(content, name, **LIMITS)


def test_rows_are_read_and_grouped_as_kartaa_names_them():
    got = parse(report([
        row(**SALE),
        row(kind="Refund", posted="18 Oct 2026 5:04:50 am UTC", **{k: str(-Decimal(v)) for k, v in SALE.items()}),
        row(kind="Shipping Services", sku="", description="Easy Ship weight handling fees",
            **{"other transaction fees": "-64.90"}),
        row(kind="SAFE-T Reimbursement", description="SAFE-T Claim ID: 1", other="28.99"),
        row(kind="Transfer", order="", sku="", description="To account ending with: 000",
            posted="29 Oct 2026 11:47:11 pm UTC", other="-100.00"),
    ]))
    assert [ln.hold for ln in got.lines] == [None] * 5
    sale, refund, ship, claim, transfer = got.lines
    assert sale.row == 15 and sale.order_id == "111-1111111-1111111" and sale.transaction_id == "20000000001"
    assert (sale.sale_amount, sale.tcs, sale.fees, sale.final_settlement) == (
        Decimal("199.00"), Decimal("-0.84"), Decimal("-2.36"), Decimal("195.80"))
    assert sale.return_amount is None and refund.return_amount == Decimal("-199.00") and refund.sale_amount is None
    assert ship.fees == Decimal("-64.90") and ship.reasons["description"] == "Easy Ship weight handling fees"
    assert claim.claims == Decimal("28.99") and claim.fees == Decimal()
    # A transfer is money sent to the bank, not earned: kept with its amount as a part, but settles 0.
    assert transfer.final_settlement == Decimal() and transfer.parts == {"transfer_to_bank": "-100.00"}
    assert transfer.fees == Decimal() and transfer.order_id is None
    # 11:47 pm UTC on 29 October is 30 October in India.
    assert transfer.payment_date.isoformat() == "2026-10-30" and got.period_to.isoformat() == "2026-10-30"


def test_buyer_location_and_product_name_are_not_kept():
    ln = parse(report([row(**SALE)])).lines[0]
    kept = str(ln)
    assert "MADE-UP" not in kept and "999999" not in kept and "Made-up product" not in kept
    assert ln.reasons == {"Transaction Status": "Released", "Transaction Release Date": "23 Oct 2026 9:30:54 pm UTC"}


def test_september_is_read_as_amazon_writes_it():
    ln = parse(report([row(posted="9 Sept 2026 6:59:17 pm UTC", **SALE)])).lines[0]
    assert ln.hold is None and ln.payment_date.isoformat() == "2026-09-10"


def test_the_key_is_stable_and_the_same_row_twice_is_held():
    first = parse(report([row(**SALE)])).lines[0]
    again = parse(report([row(**SALE)])).lines[0]
    assert first.sub_order == again.sub_order and len(first.sub_order) == 40
    twice = parse(report([row(**SALE), row(**SALE), row(sku="SKU-2", **SALE)]))
    assert [ln.hold for ln in twice.lines] == ["same_line_twice", "same_line_twice", None]


def test_a_row_that_does_not_add_up_is_held():
    assert parse(report([row(total="1.00", **SALE)])).lines[0].hold == "parts_dont_add_up"


@pytest.mark.parametrize(("change", "hold"), [
    ({"order": "12345"}, "no_sub_order"), ({"settlement": ""}, "no_transaction"), ({"posted": ""}, "no_payment_date"),
    ({"posted": "11/10/2026"}, "bad_date"), ({"total": ""}, "no_settlement"), ({"other": "abc", "total": "1"}, "bad_amount"),
])
def test_rows_missing_what_identifies_them_are_held(change, hold):
    assert parse(report([row(**{**SALE, **change})])).lines[0].hold == hold


def test_a_zip_holding_one_csv_is_read():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("report.csv", report([row(**SALE)]))
    assert len(parse(out.getvalue(), "report.zip").lines) == 1


@pytest.mark.parametrize(("content", "name", "code"), [
    (b"%PDF-1.4", "2026OctMonthlyUnifiedSummary.pdf", "file_type"),
    (b"not a zip", "report.zip", "bad_zip"),
    (b"date,amount\n1,2\n", "report.csv", "not_amazon_transactions"),
    (b"\xff\xfe\x00bad", "report.csv", "not_amazon_transactions"),
])
def test_files_that_are_not_the_report_are_refused(content, name, code):
    with pytest.raises(Refused) as refused:
        parse(content, name)
    assert refused.value.code == code


def test_a_changed_layout_is_refused():
    renamed = list(a.COLUMNS)
    renamed[renamed.index("total")] = "Total"
    note = list(a.PREAMBLE)
    note[-1] = "Note: something new"
    for content in (report([row(**SALE)], columns=renamed), report([row(**SALE)], columns=[*a.COLUMNS, "extra"]),
                    report([row(**SALE)], preamble=note), report([row(**SALE)[:-1]])):
        with pytest.raises(Refused) as refused:
            parse(content)
        assert refused.value.code == "layout_changed"


def test_an_empty_report_has_no_lines():
    got = parse(report())
    assert got.lines == [] and got.period_from is None


def test_a_file_over_the_line_cap_is_refused_not_cut_short():
    rows = [row(sku=f"SKU-{i}", **SALE) for i in range(3)]
    with pytest.raises(Refused) as refused:
        a.parse(report(rows), "r.csv", **{**LIMITS, "max_lines": 2})
    assert refused.value.code == "too_many_lines"
