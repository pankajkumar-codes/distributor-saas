"""R1-M7 slice 5: GET /returns/{instance} and /sections/{section} over a build from confirmed uploaded invoices, through the
real API on PostgreSQL. Skipped unless PG_ADMIN_URL is set."""

import uuid
from decimal import Decimal

import pytest

from .conftest import PG_ADMIN_URL, new_business
from .test_build_postgres import get, post, shop  # noqa: F401
from .test_confirm_postgres import confirm, line, month, monthly, real_readers, stage  # noqa: F401

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")


def instances(shop):  # noqa: F811
    pg, biz, _ = shop
    out = get(pg, f"/api/v1/b/{biz}/returns?fy=2026-27")
    assert out.status_code == 200, out.text
    return {r["form"]: r["instance_id"] for r in out.json()["returns"] if r["period"] == "2026-10"}


def confirmed_month(shop):  # noqa: F811
    monthly(shop)
    assert confirm(shop, stage(shop, month(shop))).status_code == 200
    return instances(shop)["GSTR1"]


def test_a_confirmed_month_shows_totals_findings_flags_and_a_draft_banner(shop):  # noqa: F811
    pg, biz, _ = shop
    inst = confirmed_month(shop)
    r = get(pg, f"/api/v1/b/{biz}/returns/{inst}")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["instance"]["instance_id"] == inst and d["instance"]["form"] == "GSTR1"
    assert d["draft"] is True and d["banner"].startswith("Draft") and d["report_only"] is True
    assert Decimal(d["totals"]["liability"]["taxable_value"]) == 850 and Decimal(d["totals"]["liability"]["igst"]) == 36
    assert all(Decimal(v) == 0 for v in d["totals"]["gap"].values())  # Table 12 agrees with the liability tables
    assert {s["name"]: s["rows_count"] for s in d["sections"]}["b2b"] == 1
    assert d["debit_notes"]["count"] == 0 and d["debit_notes"]["notice"] is None  # #462: the debit note is in it
    flags = {f["code"] for f in d["ca_flags"]}
    assert flags == {"exports_sez_rcm"}  # units are check C-18's, not something left out (#933)
    assert d["to_fill"] == {"units": [], "operator_gstins": [], "unit_hint": None}
    assert "marketplace_reports" not in flags  # only when the month has marketplace rows (#860)
    assert "C-16" not in {g["code"] for g in d["finding_groups"]}  # every rule value confirmed (#858)
    assert not {"C-07", "C-09", "C-11"} & {g["code"] for g in d["finding_groups"]}  # the invariants hold on real data
    assert len(d["fingerprint"]) == 64 and d["members_count"] == 5  # five documents, the debit note among them
    again = get(pg, f"/api/v1/b/{biz}/returns/{inst}").json()
    assert again["fingerprint"] == d["fingerprint"]  # reading changes nothing


def test_a_section_lists_its_rows_with_source_references_and_exact_amounts(shop):  # noqa: F811
    pg, biz, _ = shop
    inst = confirmed_month(shop)
    r = get(pg, f"/api/v1/b/{biz}/returns/{inst}/sections/b2b")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["has_more"] is False and d["next_cursor"] is None and len(d["rows"]) == 1
    row = d["rows"][0]
    assert row["invoice_number"] == "INV-3" and Decimal(row["taxable_value"]) == 200 and Decimal(row["cgst"]) == 18
    assert row["source_refs"] and all(s.startswith("a.xlsx row ") for s in row["source_refs"])
    assert "recipient_gstin" in row
    whole = get(pg, f"/api/v1/b/{biz}/returns/{inst}").json()
    assert d["section"] == "b2b" and d["fingerprint"] == whole["fingerprint"]  # a screen can tell pages of one build apart
    hsn_page = get(pg, f"/api/v1/b/{biz}/returns/{inst}/sections/hsn_b2c").json()
    hsn = hsn_page["rows"]
    assert hsn_page["section"] == "hsn_b2c" and hsn and all(h["source_refs"] and {"hsn", "uqc", "quantity"} <= h.keys() for h in hsn)


def test_bad_section_cursor_and_ids_are_refused(shop):  # noqa: F811
    pg, biz, _ = shop
    inst = confirmed_month(shop)
    assert get(pg, f"/api/v1/b/{biz}/returns/{inst}/sections/nope").status_code == 404
    bad = get(pg, f"/api/v1/b/{biz}/returns/{inst}/sections/b2b?cursor=abc")
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "invalid_cursor"
    assert get(pg, f"/api/v1/b/{biz}/returns/not-a-uuid").status_code == 404
    assert get(pg, f"/api/v1/b/{biz}/returns/{uuid.uuid4()}").status_code == 404


def test_only_prepare_roles_read_a_return_and_another_business_gets_404(shop):  # noqa: F811
    pg, biz, _ = shop
    inst = confirmed_month(shop)
    path = f"/api/v1/b/{biz}/returns/{inst}"
    assert get(pg, path, sub="adam").status_code == 200  # admin
    assert get(pg, path, sub="cathy").status_code == 200  # CA
    assert get(pg, path, sub="bill").status_code == 404  # billing
    assert get(pg, path, sub="mallory").status_code == 404  # not a member at all
    other = new_business(pg, "mallory")
    assert get(pg, f"/api/v1/b/{other}/returns/{inst}", sub="mallory").status_code == 404  # an id from another business
    assert get(pg, f"/api/v1/b/{other}/returns/{inst}/sections/b2b", sub="mallory").status_code == 404


def test_a_return_that_is_not_built_from_supply_lines_is_404(shop):  # noqa: F811
    pg, biz, _ = shop
    confirmed_month(shop)
    forms = instances(shop)
    assert "GSTR3B" in forms
    assert get(pg, f"/api/v1/b/{biz}/returns/{forms['GSTR3B']}").status_code == 404


def test_a_row_the_offline_tool_would_work_out_differently_is_a_c17_warning_for_that_business_only(shop):  # noqa: F811
    """C-17 through the real route: the finding names the row and both figures, and another business never sees it."""
    pg, biz, _ = shop
    monthly(shop)
    rows = [*month(shop), line("INV-9", buyer="29DEMOC9999C1Z1", taxable="1339.39", cgst="120.54", sgst="120.54", total="1580.47")]
    assert confirm(shop, stage(shop, rows)).status_code == 200
    inst = instances(shop)["GSTR1"]
    d = get(pg, f"/api/v1/b/{biz}/returns/{inst}").json()
    groups = {g["code"]: g for g in d["finding_groups"]}
    assert groups["C-17"]["count"] == 1 and groups["C-17"]["level"] == "warn"
    mine = [f for f in d["findings"] if f["code"] == "C-17"]
    assert len(mine) == 1 and "the tool will work out 120.55" in mine[0]["message"] and "a.xlsx row" in mine[0]["message"]
    other = new_business(pg, "mallory")
    assert get(pg, f"/api/v1/b/{other}/returns/{inst}", sub="mallory").status_code == 404
