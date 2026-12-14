"""The annual return worksheet's arithmetic and month statuses (#706), with no database."""

import uuid
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.modules.filing import annual

D = Decimal


def row(section, taxable="0", igst="0", cgst="0", sgst="0", cess="0", **more):
    return {"section": section, "taxable_value": D(taxable), "igst": D(igst), "cgst": D(cgst), "sgst": D(sgst),
            "cess": D(cess), "note_type": None, "hsn": None, "uqc": None, "rate": None, "quantity": None, **more}  # fmt: skip


def amounts(ws, code):
    a = next(ln for ln in ws.lines if ln.code == code).amounts
    return (a.taxable_value, a.igst, a.cgst, a.sgst, a.cess)


def test_year_of_a_financial_year():
    assert annual.year_of("2026-27") == (date(2026, 4, 1), date(2027, 3, 31))


def test_gstr1_rows_go_to_tables_4a_4b_4i_4j_and_17():
    sums = annual.Sums()
    sums.add_gstr1([
        row("b2b", "1000.00", cgst="90.00", sgst="90.00"),
        row("b2cs", "200.00", igst="10.00"),
        row("b2cl", "300000.00", igst="15000.00"),
        row("cdnur", "1000.00", igst="50.00", note_type="C"),  # a consumer's credit note comes off 4A
        row("cdnur", "400.00", igst="20.00", note_type="D"),  # and a debit note adds to it
        row("cdnr", "100.00", cgst="9.00", sgst="9.00", note_type="C"),
        row("cdnr", "40.00", igst="7.20", note_type="D"),
        row("hsn_b2b", "900.00", cgst="81.00", sgst="81.00", hsn="3401", uqc="PCS", rate=D("18"), quantity=D("9")),
        row("hsn_b2c", "200.00", igst="10.00", hsn="0902", uqc="KGS", rate=D("5"), quantity=D("2.5")),
        row("docs"),
        row("eco", "200.00", igst="10.00"),  # already in the tables above: adds nothing
    ])  # fmt: skip
    ws = sums.result()
    assert amounts(ws, "4A") == (D("299600.00"), D("14980.00"), D("0"), D("0"), D("0"))
    assert amounts(ws, "4B") == (D("1000.00"), D("0"), D("90.00"), D("90.00"), D("0"))
    assert amounts(ws, "4I") == (D("100.00"), D("0"), D("9.00"), D("9.00"), D("0"))
    assert amounts(ws, "4J") == (D("40.00"), D("7.20"), D("0"), D("0"), D("0"))
    assert ws.held_taxable_value == D("299600.00") + D("1000.00") - D("100.00") + D("40.00")
    assert [(h.hsn, h.uqc, h.rate, h.quantity, h.amounts.taxable_value) for h in ws.hsn] == [
        ("0902", "KGS", D("5"), D("2.5"), D("200.00")),
        ("3401", "PCS", D("18"), D("9"), D("900.00")),
    ]
    assert (ws.gstr1_counted, ws.gstr3b_counted) == (1, 0)


def test_months_add_up_to_the_paisa_and_hsn_rows_merge_by_code_unit_and_rate():
    sums = annual.Sums()
    for _ in range(12):
        sums.add_gstr1([
            row("b2cs", "0.10", igst="0.01"),
            row("hsn_b2c", "0.10", igst="0.01", hsn="0902", uqc="KGS", rate=D("5.00"), quantity=D("0.001")),
        ])  # fmt: skip
    ws = sums.result()
    assert amounts(ws, "4A")[:2] == (D("1.20"), D("0.12"))
    assert [(h.quantity, h.amounts.taxable_value) for h in ws.hsn] == [(D("0.012"), D("1.20"))]
    assert next(ln for ln in ws.lines if ln.code == "4A").returns == 12
    assert next(ln for ln in ws.lines if ln.code == "4B").returns == 0


def test_gstr3b_gives_6a_7_and_table_9_payable_from_3_1_a_and_d():
    sums = annual.Sums()
    outward = {"taxable": {"taxable_value": "1100.00", "igst": "10.00", "cgst": "81.00", "sgst": "81.00", "cess": "0.00"}}
    sums.add_gstr3b(outward, {
        "t4a.other.igst": "50.00", "t4a.other.cgst": "20.00", "t4a.other.sgst": "20.00", "t4a.import_goods.igst": "5.00",
        "t4b.rev_other.cgst": "1.50", "t4b.rev_other.sgst": "1.50",
        "t3_1.d.taxable_value": "500.00", "t3_1.d.igst": "25.00",
        "t4d.ineligible.igst": "99.00", "t5.composition_exempt_nil.inter": "7.00",  # not part of any line here
    })  # fmt: skip
    sums.add_gstr3b(outward, {})  # a month with nothing typed still pays its outward tax
    ws = sums.result(("Dec 2026",))
    assert amounts(ws, "6A") == (D("0"), D("55.00"), D("20.00"), D("20.00"), D("0"))
    assert amounts(ws, "7") == (D("0"), D("0"), D("1.50"), D("1.50"), D("0"))
    assert amounts(ws, "9") == (D("0"), D("45.00"), D("162.00"), D("162.00"), D("0.00"))
    assert ws.gstr3b_counted == 2 and ws.gstr3b_without_worksheet == ("Dec 2026",)


def inst(form, start, end, status):
    return SimpleNamespace(form=form, period_start=start, period_end=end, status=status)


def test_month_statuses_for_a_monthly_filer_and_what_is_left_out():
    insts = [
        inst("GSTR1", date(2026, 10, 1), date(2026, 10, 31), "filed_locked"),
        inst("GSTR3B", date(2026, 10, 1), date(2026, 10, 31), "filed_locked"),
        inst("GSTR1", date(2026, 11, 1), date(2026, 11, 30), "filed_locked"),
        inst("GSTR3B", date(2026, 11, 1), date(2026, 11, 30), "open"),
        inst("GSTR1", date(2026, 12, 1), date(2026, 12, 31), "unlocked"),
    ]
    ms = annual.months(insts, "2026-27", date(2026, 12, 14))
    by = {m.start.month: (m.gstr1, m.gstr3b) for m in ms}
    assert by[4] == ("not_in_kartaa", "not_in_kartaa")
    assert by[10] == ("filed", "filed")
    assert by[11] == ("filed", "not_filed")
    assert by[12] == ("not_filed", "not_in_kartaa")
    assert by[1] == ("upcoming", "upcoming")
    left = annual.not_counted(ms)
    assert "Apr 2026 is not in Kartaa" in left
    assert "Nov 2026 GSTR-3B is not marked filed" in left
    assert "Dec 2026 GSTR-1 is not marked filed" in left and "Dec 2026 GSTR-3B is not in Kartaa" in left
    assert not any("Jan 2027" in x or "Oct 2026" in x for x in left)


def test_a_quarterly_return_covers_its_three_months_and_a_filed_iff_is_noted():
    insts = [
        inst("GSTR1", date(2026, 10, 1), date(2026, 12, 31), "filed_locked"),
        inst("GSTR3B", date(2026, 10, 1), date(2026, 12, 31), "filed_locked"),
        inst("IFF", date(2026, 10, 1), date(2026, 10, 31), "filed_locked"),
        inst("IFF", date(2026, 11, 1), date(2026, 11, 30), "skipped"),
    ]
    ms = {m.start.month: m for m in annual.months(insts, "2026-27", date(2027, 4, 2))}
    assert [(ms[n].gstr1, ms[n].gstr3b) for n in (10, 11, 12)] == [("filed", "filed")] * 3
    assert (ms[10].iff_filed, ms[11].iff_filed) == (True, False)


def event(seq, kind, **kw):
    base = dict(turnover_band=None, exempt_limit=None, filed_on=None, arn=None, reason=None, returns_not_counted=None,
                actor_user_id=uuid.uuid4(), at=None)  # fmt: skip
    return annual.Event(seq=seq, kind=kind, **{**base, **kw})


def test_the_standing_outcome_is_the_last_one_unless_it_was_reopened():
    declared = event(1, "turnover_declared", turnover_band="up_to_limit")
    filed = event(2, "filed", arn="AA1")
    assert annual.state_of(()).outcome is None
    assert annual.state_of((declared,)).outcome is None and annual.state_of((declared,)).turnover is declared
    assert annual.state_of((declared, filed)).outcome is filed
    reopened = event(3, "reopened", reason="wrong year")
    st = annual.state_of((declared, filed, reopened))
    assert st.outcome is None and st.turnover is declared and len(st.history) == 3
    later = event(4, "turnover_declared", turnover_band="above_limit")
    assert annual.state_of((declared, filed, reopened, later)).turnover is later
    assert annual.state_of((declared, filed, later)).outcome is filed  # a turnover answer does not undo an outcome
