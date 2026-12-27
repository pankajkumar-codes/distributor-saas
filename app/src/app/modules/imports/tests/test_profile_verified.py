"""Which report layouts are verified (#533), and that the code and refdata say the same.

A run records the profile's own `verified` flag, and confirm refuses a run whose layout is not verified. The refdata
row `imports.profile.<id>.verified` is the audited record of the same fact, so the two must never drift. No database.
"""

from pathlib import Path

import pytest
import yaml

from app.modules.imports import readers
from app.modules.imports.readers import register_readers

VALUES = Path(__file__).resolve().parents[6] / "refdata" / "values" / "imports.yaml"

# Checked on 28-Nov-2026: our own template (CEO decision), and the layouts the owner's real July-September 2026 reports
# passed with scripts/check_reader.py (Flipkart after its reader learned the real SGST names and dates, #539; Amazon B2B
# from its September 2026 report, #547). The one own-invoice PDF checked can't verify that layout (#547).
VERIFIED = {"own_invoices_excel_v1", "amazon_mtr_b2c_v1", "meesho_sales_v1", "meesho_returns_v1",
            "flipkart_sales_v1", "flipkart_cashback_v1", "amazon_mtr_b2b_v1",
            "own_invoices_ai_v1",  # #732: every row is an invoice the seller checked and confirmed, in our own columns
            "own_invoices_pdf_v1"}  # #852: the owner's 14 real November 2026 invoice PDFs
UNVERIFIED: set[str] = set()


@pytest.fixture(autouse=True)
def real_readers():
    readers.clear_for_tests()
    register_readers()
    yield
    readers.clear_for_tests()


def every_reader():
    return [r for s in readers.SECTIONS for r in readers.readers_for(s)]


def current_refdata(key: str) -> str:
    # The row in force last: a later-dated row supersedes an earlier one without editing it (#852).
    rows = [e for e in yaml.safe_load(VALUES.read_text()) if e["key"] == key and not e.get("valid_to")]
    assert rows, f"{key}: no open refdata row"
    return max(rows, key=lambda e: str(e["valid_from"]))["value"]


def test_exactly_the_checked_layouts_are_verified():
    found = {r.id: r.profile().verified for r in every_reader()}
    assert set(found) == VERIFIED | UNVERIFIED
    assert {i for i, v in found.items() if v} == VERIFIED


def test_the_code_flag_and_the_refdata_row_agree_for_every_reader():
    for r in every_reader():
        assert current_refdata(f"imports.profile.{r.id}.verified") == str(r.profile().verified).lower(), r.id
