"""The build fingerprint: stable for the same lines in any order, different for one paisa or one line more."""

import uuid
from dataclasses import replace
from datetime import date
from decimal import Decimal

from app.modules.filing import build
from app.modules.filing.gstr1 import SupplyLine
from app.modules.filing.periods import ReturnInstance

INST = ReturnInstance(uuid.UUID(int=1), "19AAPFU0939F1ZS", "GSTR1", "2026-10", date(2026, 10, 1), date(2026, 10, 31),
                      None, "open")


def ln(n, taxable="100.00"):
    return SupplyLine("own_invoice", uuid.UUID(int=n), f"f.xlsx row {n}", INST.gstin, date(2026, 10, 5), f"INV-{n}",
                      "invoice", "B2CS", "19", Decimal("18"), "6109", "PCS", Decimal("1"), Decimal(taxable),
                      Decimal(), Decimal("9"), Decimal("9"), Decimal(), Decimal("118"))


def test_the_fingerprint_ignores_order_and_moves_with_one_paisa_or_one_line():
    a, b = ln(1), ln(2)
    base = build._fingerprint(INST, [a, b], 0)
    assert base == build._fingerprint(INST, [b, a], 0)
    assert base != build._fingerprint(INST, [replace(a, taxable_value=Decimal("100.01")), b], 0)
    assert base != build._fingerprint(INST, [a], 0)
    assert base != build._fingerprint(INST, [a, b], 1)  # a debit note confirmed later changes the return too


def test_an_iff_month_moving_into_or_out_of_a_quarters_tables_changes_it_and_the_own_instance_does_not():
    a, iff1, iff2 = ln(1), uuid.UUID(int=11), uuid.UUID(int=12)
    base = build._fingerprint(INST, [a], 0)
    assert base == build._fingerprint(INST, [a], 0, (), [INST.id])  # a monthly return or an IFF: the same as before
    both = build._fingerprint(INST, [a], 0, (), [INST.id, iff1, iff2])
    assert both != base
    assert both == build._fingerprint(INST, [a], 0, (), [iff2, INST.id, iff1])
    assert both != build._fingerprint(INST, [a], 0, (), [INST.id, iff1])  # #489: one month submitted or filed


def test_the_fingerprint_of_own_lines_is_the_one_it_was_before_marketplace_lines_existed():
    """A lock, the Table 13 confirmation, the worksheet and an acceptance compare fingerprints, so a return of own
    documents must not change when the code does. Pinned from the build before marketplace lines (slice D3)."""
    assert build._fingerprint(INST, [ln(1), ln(2)], 0) == "9e411545516d8392445a34efbc5c8fc1c9754c3322e62c86e51b9a0f5df6b1e1"


def test_a_marketplace_line_adds_its_operator_and_an_own_line_does_not():
    own = ln(1)
    mk = replace(own, source_kind="marketplace_row", operator_gstin="29DEMOC9999C1Z1", marketplace="meesho")
    assert build._line_key(mk) != build._line_key(replace(mk, operator_gstin="07DEMOD8888D1Z2"))
    assert build._line_key(own) == build._line_key(replace(own, operator_gstin="29DEMOC9999C1Z1"))  # an own line has none
