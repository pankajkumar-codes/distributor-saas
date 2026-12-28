"""Marketplace sales in the return (D-127, issue #544, slice D3): Table 7 rows per operator on the screen, returns netted into
the row of their own operator, the file's one OE row per place and rate (#876), and the check for a missing operator GSTIN.
Pure; synthetic values."""

import uuid
from dataclasses import replace
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.modules.filing import checks
from app.modules.filing import export_model as em
from app.modules.filing import render_json as rj
from app.modules.filing.gstr1 import Amounts, SupplyLine, build_sections
from app.modules.filing.table13 import suggest

D = Decimal
SELLER = "19AAACX1111A1Z2"
ECO = "29DEMOC9999C1Z1"
ECO2 = "07DEMOD8888D1Z2"


def sale(n, *, kind="invoice", taxable="100", igst="18", number=None, operator=ECO, marketplace=True, pos="29", rate="18"):
    return SupplyLine(
        "marketplace_row" if marketplace else "own_invoice", uuid.UUID(int=n), f"mk.xlsx row {n}", SELLER,
        date(2026, 10, 5), number or f"SO-{n}_1", kind, "B2CS", pos, D(rate), "61091000", "PCS", D("1"), D(taxable),
        D(igst), D("0"), D("0"), D("0"), D("118"), operator_gstin=operator if marketplace else None,
        marketplace="meesho" if marketplace else None)


def test_marketplace_rows_are_type_e_one_per_operator_and_apart_from_the_sellers_own_sales():
    s = build_sections([sale(1), sale(2), sale(3, operator=ECO2), sale(4, marketplace=False)], kind="GSTR1")
    assert [(r.operator_gstin, r.marketplace, r.amounts.taxable_value) for r in s.b2cs] == [
        (None, False, D("100")), (ECO2, True, D("100")), (ECO, True, D("200"))]  # own first, then by operator GSTIN


def test_a_marketplace_return_nets_into_the_row_of_its_own_operator_only():
    s = build_sections([sale(1), sale(2, taxable="30", igst="5.40", kind="credit_note"), sale(3, operator=ECO2)], kind="GSTR1")
    by = {r.operator_gstin: r.amounts for r in s.b2cs}
    assert by[ECO] == Amounts(D("70"), D("12.60")) and by[ECO2].taxable_value == D("100")


def test_the_file_writes_one_type_oe_row_per_place_and_rate_with_own_and_marketplace_sales_together():  # #876
    # Both of the seller's real files (October sample, filed November GSTR-1) have every Table 7 row as OE, unique per place,
    # rate and supply type; the operator is named only in Table 14.
    s = build_sections([sale(1), sale(2, operator=ECO2), sale(3, marketplace=False), sale(4, pos="19", marketplace=False)],
                       kind="GSTR1")
    rows = [rj._small(r, rj.Options()) for r in em._small_rows(s.b2cs, "19")]
    assert [(r["pos"], r["typ"], r["sply_ty"], r["txval"], r["iamt"]) for r in rows] == [
        ("19", "OE", "INTRA", D("100"), D("18")), ("29", "OE", "INTER", D("300"), D("54"))]
    assert all("etin" not in r for r in rows)


def test_a_return_before_table_14_with_marketplace_sales_gets_no_file_and_own_sales_still_do():  # #876
    from app.modules.filing.build import ReturnBuild
    from app.modules.filing.periods import ReturnInstance

    def build(lines):
        inst = ReturnInstance(uuid.UUID(int=1), SELLER, "GSTR1", "2023-10", date(2023, 10, 1), date(2023, 10, 31), None, "open")
        return ReturnBuild(instance=inst, sections=build_sections(lines, kind="GSTR1"), liability=Amounts(),
                           hsn_total=Amounts(), gap=Amounts(), members=(), line_items=0, fingerprint="a" * 64,
                           refdata_as_of={}, ca_flags=(), debit_notes=0, draft=True, lines=tuple(lines))  # fmt: skip

    try:
        em.export_model(build([sale(1)]), marketplace_b2cs_type="E")
        raise AssertionError("a file was made")
    except em.NotRenderable as e:
        assert "January 2024" in str(e)
    assert em.export_model(build([sale(2, marketplace=False)]), marketplace_b2cs_type="E").b2cs


def test_a_marketplace_row_without_an_operator_gstin_blocks_the_file_and_nothing_is_guessed():
    s = build_sections([sale(1, operator=None), sale(2)], kind="GSTR1")
    found = checks.c21_marketplace_operator(None, SimpleNamespace(sections=s))
    assert [(f.code, f.level) for f in found] == [("C-21", "block")]
    assert checks.c21_marketplace_operator(None, SimpleNamespace(sections=build_sections([sale(2)], kind="GSTR1"))) == []


def test_the_sellers_own_number_rule_is_not_applied_to_a_marketplace_sale_in_table_7():
    ok = sale(1, number="123456789012345678_1")  # longer than 16 characters and with an underscore: the marketplace's id
    own = replace(sale(2, marketplace=False), doc_number="123456789012345678_1")
    refdata = SimpleNamespace(execute=None)
    import app.modules.filing.checks as c

    values = {"invoice.number.max_length": 16, "invoice.number.charset": __import__("re").compile(r"^[A-Za-z0-9/-]+$")}
    orig = c.value_on
    c.value_on = lambda tx, key, on: values[key]
    try:
        build = SimpleNamespace(instance=SimpleNamespace(period_end=date(2026, 10, 31)), lines=(ok, own))
        found = c.c03_document_number(refdata, build)
    finally:
        c.value_on = orig
    assert [f.source_refs for f in found] == [(own.source_ref,)]


def test_a_marketplace_number_is_never_suggested_as_the_sellers_own_series():
    assert suggest([sale(1), sale(2)]) == []
    assert [r.total for r in suggest([sale(1), sale(2, marketplace=False, number="INV-0002")])] == [1]
