"""#860 (D-201): Table 14 (supplies through e-commerce operators) and Table 8 (nil-rated supplies) in the build and the file."""

import json
from dataclasses import replace
from decimal import Decimal

from app.modules.filing import export_model as em
from app.modules.filing import render_json as rj
from app.modules.filing.gstr1 import build_sections, liability

from .test_gstr1_sections import CN, GJ, INV, KA, SOAP, TEA, WB, A, line
from .test_render_json_pure import build_of

D = Decimal
ZERO = ("0713", "KGS", D("0"))
AMAZON, FLIPKART = "19AABCA1234A1CZ", "19AACCF0683K1ZE"


def mp(ln, operator):
    return replace(ln, source_kind="marketplace_row", marketplace="amazon", operator_gstin=operator)


def test_table_14_is_one_row_per_operator_net_of_returns():
    lines = [
        mp(line("A-1", 2, INV, "B2CS", WB, SOAP, "1", "1000.00", cgst="90.00", sgst="90.00", value="1180.00"), AMAZON),
        mp(line("A-2", 3, INV, "B2CS", KA, SOAP, "1", "500.00", igst="90.00", value="590.00"), AMAZON),
        mp(line("A-R1", 4, CN, "B2CS", WB, SOAP, "1", "200.00", cgst="18.00", sgst="18.00", value="236.00"), AMAZON),
        mp(line("F-1", 5, INV, "B2CS", WB, TEA, "1", "100.00", cgst="2.50", sgst="2.50", value="105.00"), FLIPKART),
        line("OWN-1", 6, INV, "B2CS", WB, SOAP, "1", "999.00", cgst="89.91", sgst="89.91", value="1178.82"),
    ]  # fmt: skip
    s = build_sections(lines)
    assert [(r.operator_gstin, r.amounts.taxable_value, r.amounts.igst, r.amounts.cgst) for r in s.eco] == [
        (AMAZON, D("1300.00"), D("90.00"), D("72.00")),
        (FLIPKART, D("100.00"), D("0.00"), D("2.50")),
    ]
    assert s.eco[0].source_refs == ("A-1", "A-2", "A-R1")
    # Table 14 repeats sales already in Table 7: the liability counts them once.
    assert liability(s).taxable_value == D("1300.00") + D("100.00") + D("999.00")


def test_table_14_leaves_out_a_row_with_no_operator_and_one_that_nets_to_zero():
    lines = [
        mp(line("A-1", 2, INV, "B2CS", WB, SOAP, "1", "100.00", cgst="9.00", sgst="9.00", value="118.00"), AMAZON),
        mp(line("A-R1", 3, CN, "B2CS", WB, SOAP, "1", "100.00", cgst="9.00", sgst="9.00", value="118.00"), AMAZON),
        mp(line("X-1", 4, INV, "B2CS", WB, SOAP, "1", "50.00", cgst="4.50", sgst="4.50", value="59.00"), None),
    ]  # fmt: skip
    assert build_sections(lines).eco == ()


def test_an_iff_has_its_own_table_14_for_its_marketplace_b2b_invoices():
    """#872: a QRMP seller's IFF month reports its marketplace B2B sales in its own Table 14 (GSTR-1/IFF advisory), so the
    quarter's GSTR-1, built from its own lines, neither loses nor repeats them."""
    lines = [mp(line("A-1", 2, INV, "B2B", WB, SOAP, "1", "100.00", cgst="9.00", sgst="9.00", value="118.00", buyer=A),
                AMAZON)]  # fmt: skip
    assert [(r.operator_gstin, r.amounts.taxable_value) for r in build_sections(lines, kind="IFF").eco] == [
        (AMAZON, D("100.00"))]


def test_zero_rate_lines_go_to_table_8_by_kind_of_supply_and_not_to_the_taxable_tables():
    lines = [
        line("INV-1", 2, INV, "B2CS", WB, ZERO, "10", "1000.00", value="1000.00"),
        line("INV-2", 3, INV, "B2CS", GJ, ZERO, "5", "400.00", value="400.00"),
        line("INV-3", 4, INV, "B2B", WB, ZERO, "2", "300.00", value="300.00", buyer=A),
        line("CN-1", 5, CN, "B2CS", WB, ZERO, "1", "100.00", value="100.00"),
        line("INV-4", 6, INV, "B2CS", WB, SOAP, "1", "100.00", cgst="9.00", sgst="9.00", value="118.00"),
    ]  # fmt: skip
    s = build_sections(lines)
    assert [(r.supply_type, r.amounts.taxable_value) for r in s.nil] == [
        ("INTRAB2B", D("300.00")), ("INTRB2C", D("400.00")), ("INTRAB2C", D("900.00"))]
    assert all(r.rate != 0 for r in s.b2cs) and all(r.rate != 0 for r in s.b2b)
    assert [r.amounts.taxable_value for r in s.b2cs] == [D("100.00")]
    assert liability(s).taxable_value == D("1700.00")  # the nil value is part of the month's outward supplies
    assert {r.rate for r in s.hsn_b2c} == {D("0"), D("18")}  # Table 12 still lists the 0% HSN


def test_the_file_has_supeco_after_b2b_and_nil_before_hsn():
    lines = [
        mp(line("A-1", 2, INV, "B2CS", WB, SOAP, "1", "1000.00", cgst="90.00", sgst="90.00", value="1180.00"), AMAZON),
        line("INV-1", 3, INV, "B2CS", WB, ZERO, "10", "500.00", value="500.00"),
    ]  # fmt: skip
    model = em.export_model(build_of(lines))
    assert em.NOT_IN_FILE == () and model.eco and model.nil
    doc = json.loads(rj.render_json(model))
    keys = list(doc)
    assert keys.index("supeco") < keys.index("b2cs") and keys.index("nil") < keys.index("hsn")
    (row,) = doc["supeco"]["clttx"]
    assert row == {"etin": AMAZON, "suppval": 1000.0, "igst": 0.0, "cgst": 90.0, "sgst": 90.0, "cess": 0.0, "flag": "N"}
    assert doc["nil"]["inv"] == [{"sply_ty": "INTRAB2C", "nil_amt": 500.0, "expt_amt": 0, "ngsup_amt": 0}]
    assert "nil" in rj.unverified_tables(model)  # the Table 8 layout is not in an official schema on file
