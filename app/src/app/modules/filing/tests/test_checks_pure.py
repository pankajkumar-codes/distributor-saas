"""Checks that need no database: they read only the build's lines. The rest are tested through confirm on PostgreSQL
(imports/tests/test_checks_postgres.py)."""

import uuid
from dataclasses import replace
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.modules.filing import checks
from app.modules.filing.gstr1 import Amounts, B2BRow, B2CLRow, B2CSRow, CDNRRow, Gstr1Sections, SupplyLine

GSTIN = "19AAPFU0939F1ZS"


def ln(n=1, *, number=None, d=date(2026, 10, 5), **kw):
    base = SupplyLine("own_invoice", uuid.UUID(int=n), f"f.xlsx row {n}", GSTIN, d, number or f"INV-{n}", "invoice",
                      "B2CS", "19", Decimal("18"), "6109", "PCS", Decimal("1"), Decimal("100"), Decimal(),
                      Decimal("9"), Decimal("9"), Decimal(), Decimal("118"))
    return replace(base, **kw)


def build(*lines):
    return SimpleNamespace(lines=lines)


def test_unequal_cgst_and_sgst_are_reported_with_both_figures():
    (f,) = checks.a3_cgst_sgst_differ(None, build(ln(cgst=Decimal("10"), sgst=Decimal("8"))))
    assert f.code == "A-03" and "CGST is 10" in f.message and "SGST is 8" in f.message and not f.needs_ca_check
    assert checks.a3_cgst_sgst_differ(None, build(ln())) == []


def test_the_same_number_twice_in_one_year_is_a_block_and_a_note_when_the_years_differ():
    same_fy = build(ln(1, number="inv-9"), ln(2, number="INV-9"))
    (f,) = checks.c04_duplicate_number(None, same_fy)
    assert f.code == "C-04" and f.level == "block" and f.source_refs == ("f.xlsx row 1", "f.xlsx row 2")
    two_fy = build(ln(1, number="INV-9"), ln(2, number="INV-9", d=date(2027, 4, 2)))
    assert checks.c04_duplicate_number(None, two_fy) == []
    (note,) = checks.a4_number_in_two_years(None, two_fy)
    assert note.code == "A-04" and note.level == "info" and "2026-27" in note.message and "2027-28" in note.message


def test_a_credit_note_and_an_invoice_may_share_a_number():
    b = build(ln(1, number="9"), ln(2, number="9", doc_kind="credit_note", source_kind="own_credit_note"))
    assert checks.c04_duplicate_number(None, b) == []


def test_two_lines_of_one_document_are_not_a_duplicate():
    one_doc = build(ln(1), replace(ln(1), source_ref="f.xlsx row 2"))
    assert checks.c04_duplicate_number(None, one_doc) == []


def test_a_missing_hsn_is_a_block():
    (f,) = checks.c01_missing_hsn(None, build(ln(hsn=""), ln(2)))
    assert f.code == "C-01" and f.level == "block"


def test_the_finding_fingerprint_moves_with_the_row():
    a = checks.a3_cgst_sgst_differ(None, build(ln(1, cgst=Decimal("1"))))[0]
    b = checks.a3_cgst_sgst_differ(None, build(ln(2, cgst=Decimal("1"))))[0]
    assert a.subject_fp != b.subject_fp


def test_every_value_a_build_relies_on_has_plain_words():
    assert set(checks.RELIED_ON) <= set(checks._RELIED_ON_PLAIN)


def test_a_corrected_line_under_the_same_file_and_row_is_a_new_subject():
    old = ln(1, cgst=Decimal("1"))
    new = replace(old, sgst=Decimal("5"))  # same document id and source_ref, different figures
    assert old.source_id == new.source_id and old.source_ref == new.source_ref
    a = checks.a3_cgst_sgst_differ(None, build(old))[0]
    b = checks.a3_cgst_sgst_differ(None, build(new))[0]
    assert a.subject_fp != b.subject_fp
    for field, value in (("taxable_value", Decimal("101")), ("igst", Decimal("1")), ("cess", Decimal("1")),
                         ("hsn", "6110"), ("uqc", "KGS"), ("rate", Decimal("12"))):  # fmt: skip
        assert checks.a3_cgst_sgst_differ(None, build(replace(old, **{field: value})))[0].subject_fp != a.subject_fp


# -- C-17: the offline tool works tax out again for each row ---------------------------------------------------


def sections(**kw):
    return SimpleNamespace(sections=Gstr1Sections(kind="GSTR1", **kw))


def b2b(taxable, cgst, sgst, igst="0", rate="18", ref="f.xlsx row 1"):
    return B2BRow("29AAAAA0000A1Z5", None, "INV-1", date(2026, 10, 5), Decimal("0"), "29", Decimal(rate),
                  Amounts(Decimal(taxable), Decimal(igst), Decimal(cgst), Decimal(sgst), Decimal()), (ref,))  # fmt: skip


TOLERANCE = Decimal("0.01")  # refdata filing.tax_diff_tolerance


def c17(b, tolerance=TOLERANCE):
    return checks.c17_findings(b, tolerance)


def test_three_lines_at_one_rate_that_round_apart_are_shown_with_both_figures():
    """Golden AC5-32: lines of 1,339.39 at 18% are 120.55 per head in the tool; our sum of line-rounded tax is 120.54."""
    (f,) = c17(sections(b2b=(b2b("1339.39", "120.54", "120.54"),)))
    assert f.code == "C-17" and f.level == "info" and not f.needs_ca_check and f.source_refs == ("f.xlsx row 1",)
    assert "CGST: your invoice has 120.54, the tool will work out 120.55" in f.message
    assert "SGST: your invoice has 120.54, the tool will work out 120.55" in f.message
    assert "GSTIN" not in f.message and "29AAAAA" not in f.message


def test_a_row_the_tool_agrees_with_is_not_reported_and_the_half_paisa_rounds_up():
    assert c17(sections(b2b=(b2b("1339.39", "120.55", "120.55"),))) == []
    assert c17(sections(b2b=(b2b("100.00", "9.00", "9.00"),))) == []
    # 0.50 x 9% = 0.045 which is half a paisa: the tool's figure is 0.05, not 0.04
    (f,) = c17(sections(b2b=(b2b("0.50", "0.04", "0.04", rate="18"),)))
    assert "the tool will work out 0.05" in f.message


def test_an_interstate_row_is_compared_on_igst_alone():
    assert c17(sections(b2b=(b2b("100.00", "0", "0", igst="18.00"),))) == []
    (f,) = c17(sections(b2b=(b2b("1339.39", "0", "0", igst="241.08"),)))
    assert "IGST: your invoice has 241.08, the tool will work out 241.09" in f.message and "CGST" not in f.message


def test_every_invoice_and_note_table_is_covered_and_cess_is_not_compared():
    amounts = Amounts(Decimal("1339.39"), Decimal(), Decimal("120.54"), Decimal("120.54"), Decimal("99"))
    d = date(2026, 10, 5)
    rows = dict(
        b2b=(b2b("1339.39", "120.54", "120.54"),),
        b2cl=(B2CLRow("N", d, Decimal(), "29", Decimal("18"), amounts, ("r2",)),),
        b2cs=(B2CSRow("19", Decimal("18"), amounts, ("r3",)),),
        cdnr=(CDNRRow("29AAAAA0000A1Z5", None, "CN", d, Decimal(), "29", Decimal("18"), amounts, None, None, ("r4",)),),
    )
    found = c17(sections(**rows))
    assert [f.source_refs for f in found] == [("f.xlsx row 1",), ("r2",), ("r3",), ("r4",)]
    assert [f.message.split(",")[0] for f in found][1:3] == ["Table 5 (B2CL)", "Table 7 (B2CS)"]
    cess_only = Amounts(Decimal("100"), Decimal(), Decimal("9"), Decimal("9"), Decimal("5"))
    assert c17(sections(b2cs=(B2CSRow("19", Decimal("18"), cess_only, ("r",)),))) == []


def test_the_c17_acceptance_fingerprint_moves_with_the_row_figures():
    a = c17(sections(b2b=(b2b("1339.39", "120.54", "120.54"),)))[0]
    b = c17(sections(b2b=(b2b("1339.39", "120.53", "120.53"),)))[0]
    assert a.subject_fp != b.subject_fp


# -- C-07 and C-09: invariants of one builder ------------------------------------------------------------------

_INSTANCE = SimpleNamespace(id=uuid.UUID(int=7), form="GSTR1")


def inv(sections_, gap=None):
    return SimpleNamespace(sections=sections_, gap=gap or Amounts(), instance=_INSTANCE, fingerprint="f" * 64)


def test_b2b_rows_without_an_hsn_b2b_summary_are_a_system_block():
    from app.modules.filing.gstr1 import HSNRow

    with_b2b = Gstr1Sections(kind="GSTR1", b2b=(b2b("100", "9", "9"),))
    (f,) = checks.c07_b2b_without_hsn_summary(None, inv(with_b2b))
    assert f.code == "C-07" and f.level == "block" and "our side" in f.message and not f.needs_ca_check
    hsn = HSNRow("6109", "PCS", Decimal("18"), Decimal("1"), Amounts(Decimal("100")), ("r",))
    assert checks.c07_b2b_without_hsn_summary(None, inv(replace_sections(with_b2b, hsn_b2b=(hsn,)))) == []
    assert checks.c07_b2b_without_hsn_summary(None, inv(Gstr1Sections(kind="GSTR1"))) == []  # no B2B, nothing to summarise


def replace_sections(sections_, **kw):
    return replace(sections_, **kw)


def test_a_paisa_of_difference_between_the_tables_and_the_hsn_summary_blocks_with_the_system_wording():
    s = Gstr1Sections(kind="GSTR1")
    assert checks.c09_reconciliation(None, inv(s)) == []
    (f,) = checks.c09_reconciliation(None, inv(s, gap=Amounts(cgst=Decimal("0.01"))))
    assert f.code == "C-09" and f.level == "block" and "do not add up" in f.message and not f.needs_ca_check
    other = SimpleNamespace(**{**vars(inv(s, gap=Amounts(cgst=Decimal("0.01")))), "fingerprint": "e" * 64})
    assert checks.c09_reconciliation(None, other)[0].subject_fp != f.subject_fp


def test_a_paisa_difference_needs_nothing_and_a_bigger_one_says_to_check_the_invoice():  # D-124, D-220
    (soft,) = c17(sections(b2b=(b2b("1339.39", "120.54", "120.54"),)))
    assert "This is rounding" in soft.message and "check the invoice" not in soft.message
    (big,) = c17(sections(b2b=(b2b("1339.39", "120.50", "120.54"),)))  # CGST is four paise off, SGST one
    assert "check the invoice too" in big.message and "This is rounding" not in big.message
    assert "CGST: your invoice has 120.50, the tool will work out 120.55" in big.message
    # Neither blocks, and the figure the return carries is the invoice's. Only the bigger one asks the seller for anything.
    assert (soft.level, big.level) == ("info", "warn") and not soft.needs_ca_check and not big.needs_ca_check
    # The tolerance is the refdata value: at zero every difference reads as a larger one.
    (strict,) = c17(sections(b2b=(b2b("1339.39", "120.54", "120.54"),)), Decimal("0"))
    assert "check the invoice too" in strict.message


def test_a_difference_of_exactly_the_tolerance_is_soft_and_one_paisa_more_is_not():
    (at,) = c17(sections(b2b=(b2b("1339.39", "0", "0", igst="241.08"),)))  # tool 241.09: 0.01 off
    assert "This is rounding" in at.message
    (over,) = c17(sections(b2b=(b2b("1339.39", "0", "0", igst="241.07"),)))  # 0.02 off
    assert "check the invoice too" in over.message


def test_a_row_that_adds_up_many_rounded_lines_may_be_a_paisa_off_for_each_of_them():  # #944, D-220
    """Table 7 adds up every small sale of a state and rate. Eleven lines, each rounded, came out 6 paise from the tool."""
    def total(lines, cgst):
        refs = tuple(f"{n}.pdf row 2" for n in range(lines))
        row = replace(b2b("35400.10", cgst, cgst), source_refs=refs)
        return c17(sections(b2b=(row,)))[0]

    assert (total(11, "3186.07").level, total(5, "3186.07").level) == ("info", "warn")  # the tool: 3186.01
    assert (total(6, "3186.07").level, total(6, "3186.08").level) == ("info", "warn")  # the limit, and a paisa over it
    assert "11 lines added up at 18%" in total(11, "3186.07").message and "1.pdf" not in total(11, "3186.07").message
    assert total(11, "3186.07").source_refs[1] == "1.pdf row 2"  # still named, once


def test_a1_a_line_a_few_paise_off_still_warns_in_plain_paise():  # #944
    """An invoice whose tax was worked out on another taxable value than the one its total uses."""
    off = ln(taxable_value=Decimal("200.00"), rate=Decimal("18"), cgst=Decimal("18.02"), sgst=Decimal("18.02"), igst=Decimal("0"))
    (f,) = checks.a1_findings(build(off), TOLERANCE)
    assert f.level == "warn" and "tax is 36.04 but 18% of 200.00 is 36.00 (difference 0.04). Check the invoice." in f.message


def test_a1_a_paisa_from_per_head_rounding_is_worded_as_rounding_and_a_bigger_gap_says_check_the_invoice():  # D-124, #529
    # 499.00 at 5%: CGST 12.48 and SGST 12.48 against 24.95 (issue #529)
    rounded = ln(taxable_value=Decimal("499.00"), rate=Decimal("5"), cgst=Decimal("12.48"), sgst=Decimal("12.48"),
                 igst=Decimal("0"))
    (soft,) = checks.a1_findings(build(rounded), TOLERANCE)
    assert soft.code == "A-01" and soft.level == "info" and not soft.needs_ca_check  # reported, no acceptance needed
    assert "tax is 24.96" in soft.message and "gives 24.95" in soft.message and "a paisa from rounding" in soft.message
    assert "Check the invoice" not in soft.message
    off = replace(rounded, cgst=Decimal("12.50"), sgst=Decimal("12.50"))  # 0.05 off
    (big,) = checks.a1_findings(build(off), TOLERANCE)
    assert big.level == "warn" and not big.needs_ca_check
    assert "Check the invoice." in big.message and "a paisa from rounding" not in big.message
    (strict,) = checks.a1_findings(build(rounded), Decimal("0"))
    assert strict.level == "warn" and "Check the invoice." in strict.message  # the tolerance is the refdata value
    exact = replace(rounded, cgst=Decimal("12.475"), sgst=Decimal("12.475"))
    assert checks.a1_findings(build(exact), TOLERANCE) == []


# -- C-22 (#871) and C-23 (#873) ----------------------------------------------------------------------------------------

def fake_rates(day):
    """gst.allowed_rates as loaded: 28 ends on 1 Feb 2026 (the refdata rows)."""
    base = {Decimal(x) for x in ("0.25", "1.5", "3", "5", "6", "12", "18", "40")}
    return sorted(base | ({Decimal("28")} if day < date(2026, 2, 1) else set()))


def c22(monkeypatch, *lines):
    monkeypatch.setattr(checks, "gst_rates", lambda tx, day: fake_rates(day))
    return checks.c22_rate_not_a_gst_rate(None, build(*lines))


def test_c22_a_rate_that_is_not_a_gst_rate_on_the_day_blocks_and_names_the_row(monkeypatch):
    found = c22(monkeypatch, ln(1), ln(2, rate=Decimal("17")), ln(3, rate=Decimal("28"), d=date(2026, 2, 1)),
                ln(4, rate=Decimal("28"), d=date(2026, 1, 31)), ln(5, rate=Decimal("0")))
    assert [(f.code, f.level, f.source_refs) for f in found] == [
        ("C-22", "block", ("f.xlsx row 2",)), ("C-22", "block", ("f.xlsx row 3",))]
    assert found[0].message == "invoice INV-2 (f.xlsx row 2): 17% is not a GST rate on 05-10-2026. Check the rate on the" \
                               " document and correct the file."


def test_c22_a_note_takes_the_rate_of_its_sale(monkeypatch):
    late = date(2026, 3, 10)
    with_original = ln(1, rate=Decimal("28"), d=late, doc_kind="credit_note", original_doc_date=date(2026, 1, 20))
    no_original = ln(2, rate=Decimal("28"), d=late, doc_kind="credit_note")  # its sale may be up to a year earlier
    too_late = ln(3, rate=Decimal("28"), d=date(2027, 3, 10), doc_kind="credit_note")
    assert [f.source_refs for f in c22(monkeypatch, with_original, no_original, too_late)] == [("f.xlsx row 3",)]


def test_c23_zero_rate_sales_get_one_warning_naming_their_hsns():
    lines = (ln(1, rate=Decimal("0"), hsn="0713"), ln(2, rate=Decimal("0"), hsn="0401"), ln(3))
    (f,) = checks.c23_zero_rate_kind(None, build(*lines))
    assert (f.code, f.level, f.source_refs) == ("C-23", "warn", ("f.xlsx row 1", "f.xlsx row 2"))
    assert "HSN 0401, 0713" in f.message and "3.1(e)" in f.message
    assert checks.c23_zero_rate_kind(None, build(ln(3))) == []


# -- C-25 (#910): a marketplace's own GSTR-1 summary ------------------------------------------------------------------

def summary(taxable="1000.00", amended_rows=0, operator="19AAAAA0000A1C5"):
    return SimpleNamespace(marketplace="flipkart", taxable_value=Decimal(taxable), igst=Decimal("180.00"), cgst=Decimal(0),
                           sgst=Decimal(0), amended_rows=amended_rows, amended_periods="June 2026" if amended_rows else None,
                           operator_gstin=operator)


def c25(s, *ours, entered=None):
    return checks.c25_findings(s, tuple(map(Decimal, ours or ("1000.40", "180.07", "0", "0"))), Decimal("1.00"), "July 2026",
                               entered)


def test_c25_rounding_is_quiet_and_a_real_difference_names_each_figure():
    assert c25(summary()) == []
    (f,) = c25(summary(), "913.54", "164.44", "0", "0")
    assert (f.code, f.level) == ("C-25", "warn")
    assert "sales before tax 1000.00 in the summary, 913.54 in Kartaa; IGST 180.00 in the summary, 164.44 in Kartaa." in f.message
    assert "CGST" not in f.message
    (later,) = c25(summary(), "950.00", "171.00", "0", "0")
    assert later.subject_fp != f.subject_fp  # an acceptance covers these figures only


def test_c25_names_corrected_sales_and_another_operator_gstin():
    (f,) = c25(summary(amended_rows=2))
    assert "lists 2 corrected sales of an earlier month (June 2026)" in f.message
    (g,) = c25(summary(), entered="27AAAAA0000A1C6")
    assert "is not the one in Flipkart's own summary" in g.message and "27AAAAA" not in g.message
    assert c25(summary(), entered="19AAAAA0000A1C5") == []


# -- C-24 (#909): a marketplace report the period lacks ----------------------------------------------------------------

def gap(platform, *reports, not_added=False, month="2026-11"):
    return SimpleNamespace(platform=platform, month=month, reports=reports, not_added=not_added)


def test_c24_names_the_platform_the_report_and_the_month():
    missing, none_at_all, waiting = checks.c24_findings([
        gap("amazon", "mtr_b2b"), gap("flipkart"), gap("meesho", "returns", not_added=True)])
    assert {f.code for f in (missing, none_at_all, waiting)} == {"C-24"} and missing.level == "warn"
    assert missing.message == "Amazon's B2B report (MTR B2B) for November 2026 is not uploaded. Upload it, or accept this" \
                              " if Amazon has none for that month."
    assert none_at_all.message.startswith("No Flipkart report for November 2026 is uploaded")
    assert "is uploaded but not added to your returns" in waiting.message


def test_c24_an_acceptance_covers_only_the_same_platform_month_and_reports():
    fps = {f.subject_fp for f in checks.c24_findings([
        gap("amazon", "mtr_b2b"), gap("amazon", "mtr_b2b", month="2026-12"), gap("amazon", "mtr_b2b", not_added=True),
        gap("amazon", "mtr_b2b", "mtr_b2c")])}
    assert len(fps) == 4
    (again,) = checks.c24_findings([gap("amazon", "mtr_b2b")])
    assert again.subject_fp in fps


def test_c24_an_iff_asks_only_for_reports_that_can_name_a_registered_buyer():
    found = checks.c24_findings([gap("amazon", "mtr_b2b", "mtr_b2c"), gap("flipkart", "cashback"), gap("meesho"),
                                 gap("meesho", "returns")], iff=True)
    (f,) = found
    assert "B2B report" in f.message and "B2C report" not in f.message
