"""4(A)(5) from GSTR-2B (#889), pure: no database. Made-up GSTINs and figures, shaped like the October 2026 trial."""

import uuid
from datetime import date
from decimal import Decimal

from app.modules.imports import gstr2b
from app.modules.imports.gstr2b import Bill, Record, match
from app.modules.imports.gstr2b_itc import compute

S1, S2, S3 = "19DEMOS1111S1Z1", "29DEMOT2222T1Z2", "09DEMOU3333U1Z3"
D = Decimal
START, END = date(2026, 10, 1), date(2026, 10, 31)


def rec(number, gstin, igst="0", cgst="0", *, doc_type="invoice", section="b2b", itc=True, rc=False, day="2026-10-10"):
    d = date.fromisoformat(day)
    return Record(1, section, doc_type, gstin, "Supplier", number, gstr2b.fold(number), None, d, gstr2b.fy_of(d), None,
                  None, rc, itc, None if itc else "P", D(0), D(igst), D(cgst), D(cgst), D(0))


def bill(number, gstin, igst="0", cgst="0", day="2026-10-10"):
    d = date.fromisoformat(day)
    return Bill("bill", uuid.uuid4(), uuid.uuid4(), gstin, "Supplier", number, gstr2b.fold(number), gstr2b.fy_of(d), d,
                False, D(0), D(igst), D(cgst), D(cgst), D(0))


def run(records, bills, received=None):
    m = match(records, bills, D("1.00"), period_end=END, seen=set(), earliest=date(2025, 4, 1))
    return compute({"2026-10": m}, received or {}, START, END)


def groups(got):
    return {g.key: g for g in (*got.counted, *got.listed)}


def test_october_trial_gives_the_2b_figure_not_the_bills_total():
    bills = [bill("KA-1", S2, igst="10.95"), bill("KA-2", S2, igst="48.06"), bill("LKO-1", S3, igst="40.88"),
             bill("IN-5564", S1, igst="65.44"), bill("MC-263", S1, cgst="8232.82")]
    records = [rec("KA-1", S2, igst="10.95"), rec("KA-2", S2, igst="48.06"), rec("LKO-1", S3, igst="40.88"),
               rec("MLI-1026", S2, igst="22.48"), rec("MC-263", S1, cgst="8232.82"),
               rec("KA-C-1", S2, igst="0.36", doc_type="credit", section="cdnr"),
               rec("KA-C-2", S2, igst="9.18", doc_type="credit", section="cdnr")]
    got = run(records, bills)
    assert got.total["igst"] == D("112.83") and got.total["cgst"] == D("8232.82") == got.total["sgst"]
    g = groups(got)
    assert g["no_bill"].refs == ["MLI-1026 (Supplier)"] and g["no_bill"].taxes["igst"] == D("22.48")
    assert g["credit"].count == 2 and g["credit"].taxes["igst"] == D("9.54")
    assert g["not_in_2b"].refs == ["IN-5564 (Supplier)"] and g["not_in_2b"].taxes["igst"] == D("65.44")
    assert [x.key for x in got.counted] == ["matched", "no_bill", "credit"]


def test_itc_not_available_reverse_charge_and_amendments_are_listed_not_counted():
    records = [rec("A-1", S1, cgst="9"), rec("N-1", S2, igst="18", itc=False), rec("R-1", S1, cgst="5", rc=True),
               rec("AM-1", S1, cgst="4", section="b2ba")]
    got = run(records, [bill("A-1", S1, cgst="9")])
    assert got.total["cgst"] == D(9) and got.total["igst"] == D(0)
    g = groups(got)
    assert g["not_available"].taxes["igst"] == D(18)
    assert g["reverse_charge"].taxes["cgst"] == D(5)
    assert g["amendment"].taxes["cgst"] == D(4)


def test_goods_received_after_the_period_are_left_out_this_month():
    b = bill("G-1", S1, cgst="50")
    got = run([rec("G-1", S1, cgst="50")], [b], received={b.review_id: date(2026, 11, 3)})
    assert got.total["cgst"] == D(0)
    assert groups(got)["not_received"].taxes["cgst"] == D(50)


def test_a_bill_received_in_the_period_but_dated_earlier_is_still_checked_against_the_2b():
    b = bill("E-1", S1, cgst="7", day="2026-09-28")
    got = run([], [b], received={b.review_id: date(2026, 10, 2)})
    assert groups(got)["not_in_2b"].count == 1 and got.total["cgst"] == D(0)


def test_credit_notes_can_take_the_figure_below_zero():
    got = run([rec("C-1", S1, cgst="30", doc_type="credit", section="cdnr")], [])
    assert got.total["cgst"] == D(-30)


def test_a_month_without_a_2b_builds_no_figure():
    m = match([rec("A-1", S1, cgst="9")], [], D("1.00"), period_end=END, seen=set(), earliest=date(2025, 4, 1))
    got = compute({"2026-10": m, "2026-11": None}, {}, START, date(2026, 11, 30))
    assert got.missing == ("2026-11",) and got.periods == ("2026-10",)
    assert all(v == 0 for v in got.total.values())


def test_money_stays_decimal():
    got = run([rec("A-1", S1, igst="0.10"), rec("A-2", S1, igst="0.20")], [])
    assert got.total["igst"] == D("0.30") and isinstance(got.total["igst"], Decimal)
