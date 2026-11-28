"""Marketplace sales in the return (D-127, issue #544, slice D3): Table 7 type E per operator, returns netted into the row
of their own operator, the file's `typ` and `etin`, and the check for a missing operator GSTIN. Pure; synthetic values."""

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


def test_the_file_writes_type_e_with_the_operators_gstin_and_own_sales_stay_type_oe():
    s = build_sections([sale(1), sale(2, marketplace=False)], kind="GSTR1")
    model = em.ExportModel(gstin=SELLER, period="102026", b2cs=tuple(
        em.SmallRow(r.pos_state_code, r.rate, False, r.amounts, r.operator_gstin) for r in s.b2cs))
    typs = {r.get("etin", "-"): r["typ"] for r in (rj._small(r, rj.Options()) for r in model.b2cs)}
    assert typs == {"-": "OE", ECO: "E"}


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
