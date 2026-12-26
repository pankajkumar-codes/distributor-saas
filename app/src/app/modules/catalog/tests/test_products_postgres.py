"""Products and rate history through the API on PostgreSQL, as app_rw with FORCE
row-level security (LLD-3 §12: AC3-1 to AC3-10, AC3-15 to AC3-20 for products).

The clock is frozen at 2026-10-27 IST. Rates and dates come from the GST expert's
table in team/gst/refdata-rates-uqc.md §2. Skipped unless PG_ADMIN_URL is set.
"""

import threading
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app import api as app_api
from platform_common.clock import IST, FrozenClock, get_clock

from ..interface import mark_used, product_for_line, products_for_lines, setup_counts
from .conftest import PG_ADMIN_URL, as_user, ctx, new_business, seed_member, user_id

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")

TODAY = date(2026, 10, 27)


@pytest.fixture()
def shop(pg):
    app_api.app.dependency_overrides[get_clock] = lambda: FrozenClock(datetime(2026, 10, 27, 12, tzinfo=IST))
    biz = new_business(pg, "alice")
    return pg, biz


def url(biz, path=""):
    return f"/api/v1/b/{biz}/products{path}"


def post(pg, path, body=None, sub="alice", key=None, **headers):
    return pg.client.post(path, json=body or {},
                          headers={**as_user(sub), "Idempotency-Key": key or uuid.uuid4().hex, **headers})


def product(code="SOAP-1", rate="18", valid_from="2026-04-01", **extra):
    body = {"code": code, "name": "Neem soap 100 g", "hsn": "3401", "uqc": "PCS", "sale_rate": "45.50", "mrp": "53.69",
            "tax_category": "taxable", "rate": {"rate": rate, "valid_from": valid_from}}
    body.update(extra)
    return body


def make(pg, biz, sub="alice", **kw):
    r = post(pg, url(biz), product(**kw), sub=sub)
    assert r.status_code == 201, r.text
    return r.json()


def audit_actions(pg, biz):
    with pg.owner.connect() as c:
        return [a for (a,) in c.execute(text("select action from platform.audit_log where business_id = :b"
                                             " order by at, id"), {"b": biz})]


# --- Create, read, the refdata checks ----------------------------------------------


def test_create_and_read_a_product_with_its_first_rate(shop):
    pg, biz = shop
    p = make(pg, biz, hsn="34011190")
    assert (p["code"], p["sale_rate"], p["uqc"], p["version"], p["in_use"], p["status"]) == (
        "SOAP-1", "45.50", "PCS", 1, False, "active")
    assert p["rate_on"]["rate"] == "18" and p["rate_on"]["valid_from"] == "2026-04-01"
    assert "confirmed" not in p["rate_on"] and p["warnings"] == []  # no "confirmed with CA" mark (#832)
    assert [(r["rate"], r["valid_until"], r["voided"], r["source"]) for r in p["rates"]] == [("18", None, False, "manual")]
    assert p["rates"][0]["added_at"]
    got = pg.client.get(url(biz, f"/{p['id']}"), headers=as_user("alice")).json()
    assert got == p
    assert audit_actions(pg, biz)[-2:] == ["product.created", "product.rate_added"]


@pytest.mark.parametrize(
    ("rate", "valid_from", "status", "code"),
    [
        ("18", "2025-10-01", 201, None),
        ("12", "2025-09-21", 201, None),  # the old regime
        ("12", "2025-09-22", 201, None),  # bricks and tiles, 14/2025-CT(Rate) (#727)
        ("12", "2026-02-01", 201, None),
        ("6", "2026-02-01", 201, None),  # kept, with an invoice warning (OQ-NT-4)
        ("40", "2025-09-21", 422, "rate_not_allowed"),
        ("28", "2026-01-31", 201, None),
        ("28", "2026-02-01", 422, "rate_not_allowed"),
        ("1.5", "2022-07-17", 422, "rate_not_allowed"),
        ("0", "2026-04-01", 422, "rate_not_allowed"),  # 0 is a tax category, not a rate
        ("18.00", "2026-04-01", 201, None),  # compared as Decimal
        ("18", "2017-06-30", 422, "valid_from_out_of_range"),  # before gst.regime_start_date
        ("18", "2027-10-28", 201, None),  # 366 days ahead is the limit
        ("18", "2027-10-29", 422, "valid_from_out_of_range"),
    ],
)
def test_rates_are_checked_against_the_dated_refdata_list(shop, rate, valid_from, status, code):
    pg, biz = shop
    r = post(pg, url(biz), product(code=f"P-{uuid.uuid4().hex[:6]}", rate=rate, valid_from=valid_from))
    assert r.status_code == status, r.text
    if code:
        assert r.json()["error"]["code"] == code and r.json()["error"]["field"] in ("rate", "valid_from")


def test_the_app_never_fills_a_rate(shop):
    """AC3-4: a taxable product without a rate is refused, cess or not; other categories
    can't carry one."""
    pg, biz = shop
    for extra in ({}, {"has_cess": True}):
        body = product(code=f"N-{uuid.uuid4().hex[:6]}", **extra)
        body.pop("rate")
        r = post(pg, url(biz), body)
        assert r.status_code == 422 and r.json()["error"]["code"] == "rate_required"
    r = post(pg, url(biz), product(code="EX-1", tax_category="exempt"))
    assert r.status_code == 422 and r.json()["error"]["code"] == "rate_not_allowed"
    body = product(code="EX-1", tax_category="exempt")
    body.pop("rate")
    ex = post(pg, url(biz), body)
    assert ex.status_code == 201 and ex.json()["rate_on"] is None and ex.json()["rates"] == []
    assert "not_taxable" in [w["code"] for w in ex.json()["warnings"]]
    cess = make(pg, biz, code="CESS-1", has_cess=True)
    assert "cess_not_supported" in [w["code"] for w in cess["warnings"]]


@pytest.mark.parametrize(
    ("hsn", "ok"),
    [("3401", True), ("340111", True), ("34011190", True), ("0000", True), ("", True), (None, True),
     ("340", False), ("34011", False), ("3401119", False), ("340111901", False), ("34O1", False),
     ("85 17", False), ("３４０１", False)],
)
def test_hsn_shape_comes_from_refdata(shop, hsn, ok):
    pg, biz = shop
    r = post(pg, url(biz), product(code=f"H-{uuid.uuid4().hex[:6]}", hsn=hsn))
    assert (r.status_code == 201) is ok, r.text
    if not ok:
        assert r.json()["error"]["code"] == "hsn_invalid"
    elif not hsn:
        assert "hsn_missing" in [w["code"] for w in r.json()["warnings"]]


def test_field_checks(shop):
    pg, biz = shop
    cases = [
        ({"uqc": "XYZ"}, "uqc_unknown"),
        ({"uqc": "pcs"}, None),  # stored upper-case
        ({"sale_rate": "12.345"}, "sale_rate_invalid"),
        ({"sale_rate": "-1"}, "sale_rate_invalid"),
        ({"code": "has space"}, "code_invalid"),
        ({"code": "x" * 41}, "code_invalid"),
        ({"name": "   "}, "name_invalid"),
        ({"name": "x" * 400}, "name_invalid"),
    ]
    for extra, code in cases:
        body = product(**{"code": f"F-{uuid.uuid4().hex[:6]}", **extra})
        r = post(pg, url(biz), body)
        if code is None:
            assert r.status_code == 201 and r.json()["uqc"] == "PCS"
        else:
            assert r.status_code == 422 and r.json()["error"]["code"] == code, (extra, r.text)
    # AC3-15: money is a decimal string, never a JSON number.
    r = post(pg, url(biz), product(code="F-NUM", sale_rate=45.5))
    assert r.status_code == 422
    r = post(pg, url(biz), product(code="F-NUM", rate=18))
    assert r.status_code == 422
    units = pg.client.get(f"/api/v1/b/{biz}/units", headers=as_user("alice")).json()
    assert {"code": "NOS", "name": "Numbers"} in units and len(units) == 45


def test_null_flags_json_number_rates_and_unknown_fields_are_refused(shop):  # #52 review
    pg, biz = shop
    h = as_user("alice")
    p = make(pg, biz, code="CESS-1", has_cess=True)
    for body, code in (({"has_cess": None}, "has_cess_invalid"), ({"tax_category": None}, "tax_category_invalid")):
        r = pg.client.patch(url(biz, f"/{p['id']}"), json=body, headers={**h, "If-Match": "1"})
        assert (r.status_code, r.json()["error"]["code"]) == (422, code)
    again = pg.client.get(url(biz, f"/{p['id']}"), headers=h).json()
    assert (again["has_cess"], again["version"]) == (True, 1)
    assert "cess_not_supported" in [w["code"] for w in again["warnings"]]
    assert post(pg, url(biz), product(code="NUM-1", rate=18)).status_code == 422  # AC3-15
    assert post(pg, url(biz, f"/{p['id']}/rates"), {"rate": 12, "valid_from": "2026-10-01"}).status_code == 422
    assert post(pg, url(biz), product(code="EXTRA-1", colour="red")).status_code == 422


def test_product_names_refuse_control_characters(shop):  # #56 review, shared checks.name
    pg, biz = shop
    r = post(pg, url(biz), product(code="TAB-1", name="Neem\tsoap"))
    assert (r.status_code, r.json()["error"]["code"]) == (422, "text_invalid")


def test_code_is_unique_ignoring_case_including_archived_and_barcode_among_active(shop):
    """AC3-8."""
    pg, biz = shop
    a = make(pg, biz, code="ABC-1", barcode="8901")
    r = post(pg, url(biz), product(code="abc-1"))
    assert r.status_code == 422 and r.json()["error"]["code"] == "code_taken"
    assert post(pg, url(biz, f"/{a['id']}/archive")).status_code == 200
    r = post(pg, url(biz), product(code="Abc-1"))
    assert r.status_code == 422 and r.json()["error"]["code"] == "code_taken"
    # The barcode is free once its product is archived, and unarchive then refuses.
    b = make(pg, biz, code="ABC-2", barcode="8901")
    r = post(pg, url(biz, f"/{a['id']}/unarchive"))
    assert r.status_code == 422 and r.json()["error"]["code"] == "barcode_taken"
    r = post(pg, url(biz), product(code="ABC-3", barcode="8901"))
    assert r.status_code == 422 and r.json()["error"]["code"] == "barcode_taken"
    assert b["barcode"] == "8901"


def test_a_retry_with_the_same_key_creates_one_product(shop):
    pg, biz = shop
    key = uuid.uuid4().hex
    first = post(pg, url(biz), product(code="RETRY"), key=key)
    again = post(pg, url(biz), product(code="RETRY"), key=key)
    assert first.status_code == 201 and again.json()["id"] == first.json()["id"]
    with pg.owner.connect() as c:
        assert c.execute(text("select count(*) from catalog.products where business_id = :b"), {"b": biz}).scalar() == 1


# --- Rate history -----------------------------------------------------------------


def test_rate_history_add_void_and_the_last_rate_rule(shop):
    pg, biz = shop
    p = make(pg, biz, rate="12", valid_from="2025-04-01")
    pid = p["id"]
    r = post(pg, url(biz, f"/{pid}/rates"), {"rate": "18", "valid_from": "2025-09-22"})
    assert r.status_code == 201 and r.json()["version"] == 2  # a rate add bumps version [RM43-6]
    assert r.json()["rate_on"]["rate"] == "18"
    assert r.json()["rate_changed_within_warning_window"] is False  # 400 days ago
    r = post(pg, url(biz, f"/{pid}/rates"), {"rate": "5", "valid_from": "2026-10-20"})
    assert r.json()["rate_changed_within_warning_window"] is True  # 7 days ago
    rates = r.json()["rates"]
    assert [(x["rate"], x["valid_from"], x["valid_until"]) for x in rates] == [
        ("12", "2025-04-01", "2025-09-22"), ("18", "2025-09-22", "2026-10-20"), ("5", "2026-10-20", None)]
    r = post(pg, url(biz, f"/{pid}/rates"), {"rate": "18", "valid_from": "2026-10-20"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "rate_exists_on_date"

    middle = rates[1]["id"]
    for reason in (None, "", "   "):
        r = post(pg, url(biz, f"/{pid}/rates/{middle}/void"), {"reason": reason})
        assert r.status_code == 422 and r.json()["error"]["code"] == "reason_required"
    r = post(pg, url(biz, f"/{pid}/rates/{middle}/void"), {"reason": "typed the wrong date"})
    assert r.status_code == 201
    assert [(x["rate"], x["voided"], x["valid_until"]) for x in r.json()["rates"]] == [
        ("12", False, "2026-10-20"), ("18", True, None), ("5", False, None)]
    on = pg.client.get(url(biz, f"/{pid}?on=2026-01-01"), headers=as_user("alice")).json()
    assert on["rate_on"]["rate"] == "12"  # the earlier row now covers the gap

    # Voiding down to one live row is fine; the last one is refused.
    assert post(pg, url(biz, f"/{pid}/rates/{rates[0]['id']}/void"), {"reason": "wrong"}).status_code == 201
    r = post(pg, url(biz, f"/{pid}/rates/{rates[2]['id']}/void"), {"reason": "wrong"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "last_rate"
    with pg.owner.connect() as c:
        reasons = c.execute(text("select action, reason from platform.audit_log where business_id = :b"
                                 " and action = 'product.rate_voided' order by at"), {"b": biz}).all()
    assert [tuple(x) for x in reasons] == [("product.rate_voided", "typed the wrong date"),
                                           ("product.rate_voided", "wrong")]


def test_rate_tables_are_insert_only_for_app_rw(shop):
    """AC3-2."""
    pg, biz = shop
    p = make(pg, biz)
    alice = user_id(pg.owner, "alice")
    for sql in (
        "update catalog.product_rates set rate = 5",
        "delete from catalog.product_rates",
        "update catalog.product_rate_voids set reason = 'x'",
        "delete from catalog.product_rate_voids",
        "update catalog.product_rate_confirmations set note = 'x'",
        "delete from catalog.product_rate_confirmations",
        "delete from catalog.products",
    ):
        with pytest.raises(DBAPIError) as e, pg.app_rw.begin() as c:
            ctx(c, alice, biz)
            c.execute(text(sql))
        assert e.value.orig.sqlstate == "42501", sql
    assert p["id"]


def test_two_concurrent_adds_on_one_date_make_one_row(shop):
    """AC3-3, on two connections: the second waits on the product's row lock."""
    pg, biz = shop
    pid = make(pg, biz)["id"]
    results = []

    def add():
        results.append(post(pg, url(biz, f"/{pid}/rates"), {"rate": "5", "valid_from": "2026-11-01"}).status_code)

    threads = [threading.Thread(target=add) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == [201, 409]
    with pg.owner.connect() as c:
        n = c.execute(text("select count(*) from catalog.product_rates where product_id = :p"
                           " and valid_from = '2026-11-01'"), {"p": pid}).scalar()
    assert n == 1


def _old_confirmation(pg, biz, rate_id):
    """A confirmation saved before #832 took the mark away: kept, never shown."""
    with pg.owner.begin() as c:
        c.execute(text("insert into catalog.product_rate_confirmations (id, business_id, rate_id, action, note, created_by)"
                       " values (:id, :b, :r, 'confirm', 'old note', :me)"),
                  {"id": uuid.uuid4(), "b": biz, "r": rate_id, "me": user_id(pg.owner, "alice")})


def test_rates_carry_no_ca_mark_and_old_confirmations_are_kept(shop):
    """#832: a GST rate is the seller's own choice. The confirm and unconfirm routes and the "rate not confirmed"
    filter are gone; confirmations saved earlier stay in their insert-only table and change nothing shown."""
    pg, biz = shop
    p = make(pg, biz)
    rid = p["rates"][0]["id"]
    for action, body in (("confirm", {}), ("unconfirm", {"reason": "x"})):
        r = post(pg, url(biz, f"/{p['id']}/rates/{rid}/{action}"), body)
        assert r.status_code in (404, 405), action
    r = pg.client.get(url(biz, "?filter=rate_unconfirmed"), headers=as_user("alice"))
    assert r.status_code == 422
    listed = pg.client.get(url(biz), headers=as_user("alice")).json()
    assert "rate_unconfirmed" not in listed["counts"] and "confirmed" not in listed["items"][0]["rate_on"]
    _old_confirmation(pg, biz, rid)
    got = pg.client.get(url(biz, f"/{p['id']}"), headers=as_user("alice")).json()
    assert got == p
    with pg.owner.connect() as c:
        assert c.execute(text("select count(*) from catalog.product_rate_confirmations")).scalar() == 1


def test_ca_reads_but_never_writes(shop):
    """AC3-6 for the product routes."""
    pg, biz = shop
    seed_member(pg, biz, "cara", "ca")
    p = make(pg, biz)
    pid, rid = p["id"], p["rates"][0]["id"]
    assert pg.client.get(url(biz), headers=as_user("cara")).status_code == 200
    assert pg.client.get(url(biz, f"/{pid}"), headers=as_user("cara")).status_code == 200
    writes = [
        post(pg, url(biz), product(code="CA-1"), sub="cara"),
        pg.client.patch(url(biz, f"/{pid}"), json={"name": "x"}, headers={**as_user("cara"), "If-Match": "1"}),
        post(pg, url(biz, f"/{pid}/archive"), sub="cara"),
        post(pg, url(biz, f"/{pid}/rates"), {"rate": "5", "valid_from": "2026-11-01"}, sub="cara"),
        post(pg, url(biz, f"/{pid}/rates/{rid}/void"), {"reason": "x"}, sub="cara"),
        pg.client.delete(url(biz, f"/{pid}"), headers={**as_user("cara"), "If-Match": "1"}),
    ]
    assert [w.status_code for w in writes] == [404] * 6


def test_another_business_ids_look_unknown(shop):
    """AC3-7 for products and rates: every route with B's IDs, as A's owner, is 404."""
    pg, biz = shop
    other = new_business(pg, "bob")
    theirs = make(pg, other, sub="bob")
    pid, rid = theirs["id"], theirs["rates"][0]["id"]
    calls = [
        pg.client.get(url(biz, f"/{pid}"), headers=as_user("alice")),
        pg.client.patch(url(biz, f"/{pid}"), json={"name": "x"}, headers={**as_user("alice"), "If-Match": "1"}),
        post(pg, url(biz, f"/{pid}/archive")),
        post(pg, url(biz, f"/{pid}/rates"), {"rate": "5", "valid_from": "2026-11-01"}),
        post(pg, url(biz, f"/{pid}/rates/{rid}/void"), {"reason": "x"}),
        pg.client.delete(url(biz, f"/{pid}"), headers={**as_user("alice"), "If-Match": "1"}),
        # A's own product with B's rate ID.
        post(pg, url(biz, f"/{make(pg, biz)['id']}/rates/{rid}/void"), {"reason": "x"}),
        # And alice in B's URL, where she isn't a member.
        pg.client.get(url(other), headers=as_user("alice")),
    ]
    assert [c.status_code for c in calls] == [404] * len(calls)
    assert pg.client.get(url(biz), headers=as_user("alice")).json()["items"][0]["code"] == "SOAP-1"


def test_a_rate_row_cant_point_at_another_business_product(shop):
    """The composite foreign key: RLS doesn't apply to foreign key checks."""
    pg, biz = shop
    other = new_business(pg, "bob")
    theirs = make(pg, other, sub="bob")
    alice = user_id(pg.owner, "alice")
    with pytest.raises(DBAPIError) as e, pg.app_rw.begin() as c:
        ctx(c, alice, biz)
        c.execute(text("insert into catalog.product_rates (id, business_id, product_id, rate, valid_from, source,"
                       " created_by) values (gen_random_uuid(), :b, :p, 18, '2026-01-01', 'manual', :u)"),
                  {"b": biz, "p": theirs["id"], "u": alice})
    assert e.value.orig.sqlstate == "23503"


# --- Edit, archive, delete ---------------------------------------------------------


def test_patch_needs_the_current_version(shop):
    """AC3-10, L3-9."""
    pg, biz = shop
    p = make(pg, biz)
    h = as_user("alice")
    r = pg.client.patch(url(biz, f"/{p['id']}"), json={"name": "Neem soap 125 g"}, headers=h)
    assert r.status_code == 422 and r.json()["error"]["code"] == "if_match_required"
    r = pg.client.patch(url(biz, f"/{p['id']}"), json={"name": "Neem soap 125 g", "hsn": None},
                        headers={**h, "If-Match": "1"})
    assert r.status_code == 200 and r.json()["version"] == 2 and r.json()["hsn"] is None
    r = pg.client.patch(url(biz, f"/{p['id']}"), json={"name": "Lost edit"}, headers={**h, "If-Match": "1"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "stale_record"
    assert pg.client.get(url(biz, f"/{p['id']}"), headers=h).json()["name"] == "Neem soap 125 g"
    # Archive takes no If-Match and is a no-op the second time, but bumps version [RM43-7].
    assert post(pg, url(biz, f"/{p['id']}/archive")).json()["version"] == 3
    assert post(pg, url(biz, f"/{p['id']}/archive")).json()["version"] == 3
    assert audit_actions(pg, biz).count("product.archived") == 1
    assert pg.client.get(url(biz), headers=h).json()["items"] == []
    assert len(pg.client.get(url(biz, "?status=archived"), headers=h).json()["items"]) == 1


def test_a_product_not_yet_invoiced_can_move_between_taxable_and_not(shop):
    """Pankaj's retest (2026-11-23): Exempt to Taxable on edit, with the rate in the same request.
    Leaving taxable voids the live rates (kept, with the reason); a used product stays locked."""
    pg, biz = shop
    h = as_user("alice")
    body = product(code="MOVE-1", tax_category="exempt")
    body.pop("rate")
    r = post(pg, url(biz), body)
    assert r.status_code == 201, r.text
    p = r.json()
    pid = p["id"]
    assert p["rates"] == [] and p["rate_on"] is None
    patch = lambda body, v: pg.client.patch(url(biz, f"/{pid}"), json=body, headers={**h, "If-Match": str(v)})  # noqa: E731
    r = patch({"tax_category": "taxable"}, 1)
    assert r.status_code == 422 and r.json()["error"]["code"] == "rate_required"
    r = patch({"tax_category": "taxable", "rate": {"rate": "7", "valid_from": "2026-04-01"}}, 1)
    assert r.status_code == 422 and r.json()["error"]["code"] == "rate_not_allowed"
    r = patch({"tax_category": "nil_rated", "rate": {"rate": "18", "valid_from": "2026-04-01"}}, 1)
    assert r.status_code == 422 and r.json()["error"]["code"] == "rate_not_allowed"
    r = patch({"tax_category": "taxable", "rate": {"rate": "18", "valid_from": "2026-04-01"}}, 1)
    assert r.status_code == 200, r.text
    got = r.json()
    assert (got["tax_category"], got["rate_on"]["rate"], got["version"]) == ("taxable", "18", 2)
    assert [(x["rate"], x["voided"]) for x in got["rates"]] == [("18", False)]
    # Already taxable: a later rate goes through the rate history, not the edit.
    r = patch({"name": "Neem soap", "rate": {"rate": "5", "valid_from": "2026-10-01"}}, 2)
    assert r.status_code == 422 and r.json()["error"]["code"] == "rate_not_allowed"
    r = patch({"tax_category": "nil_rated"}, 2)
    assert r.status_code == 200, r.text
    got = r.json()
    assert (got["tax_category"], got["rate_on"]) == ("nil_rated", None)
    assert [(x["rate"], x["voided"]) for x in got["rates"]] == [("18", True)]
    actions = audit_actions(pg, biz)
    assert actions.count("product.rate_added") == 1 and actions.count("product.rate_voided") == 1
    # Back to taxable: the voided rate doesn't come back; the new one is the only live rate.
    r = patch({"tax_category": "taxable", "rate": {"rate": "5", "valid_from": "2026-04-01"}}, 3)
    assert r.status_code == 200, r.text
    assert r.json()["rate_on"]["rate"] == "5"
    # Once on an invoice, the category can't cross sides any more.
    alice = user_id(pg.owner, "alice")
    with pg.app_rw.begin() as c:
        ctx(c, alice, biz)
        mark_used(c, [uuid.UUID(pid)])
    r = patch({"tax_category": "exempt"}, 4)
    assert r.status_code == 422 and r.json()["error"]["code"] == "tax_category_locked"
    r = patch({"tax_category": "taxable"}, 4)  # same side: nothing to lock, nothing changes
    assert r.status_code == 200 and r.json()["version"] == 4


def test_delete_is_a_soft_delete_that_keeps_the_rate_history(shop):
    """AC3-18 [RM43-1], AC3-9."""
    pg, biz = shop
    p = make(pg, biz, code="GONE-1", rate="12", valid_from="2025-04-01")
    pid = p["id"]
    post(pg, url(biz, f"/{pid}/rates"), {"rate": "18", "valid_from": "2025-09-22"})
    second = pg.client.get(url(biz, f"/{pid}"), headers=as_user("alice")).json()
    post(pg, url(biz, f"/{pid}/rates/{second['rates'][0]['id']}/void"), {"reason": "wrong"})
    _old_confirmation(pg, biz, second["rates"][1]["id"])
    version = pg.client.get(url(biz, f"/{pid}"), headers=as_user("alice")).json()["version"]
    h = {**as_user("alice")}
    r = pg.client.delete(url(biz, f"/{pid}"), headers={**h, "If-Match": str(version - 1)})
    assert r.status_code == 409 and r.json()["error"]["code"] == "stale_record"
    assert pg.client.delete(url(biz, f"/{pid}"), headers={**h, "If-Match": str(version)}).status_code == 204
    assert pg.client.get(url(biz, f"/{pid}"), headers=h).status_code == 404
    assert pg.client.get(url(biz, "?status=all&q=gone"), headers=h).json()["items"] == []
    assert pg.client.delete(url(biz, f"/{pid}"), headers={**h, "If-Match": str(version + 1)}).status_code == 404
    with pg.owner.connect() as c:
        kept = [c.execute(text(f"select count(*) from catalog.{t}")).scalar()
                for t in ("product_rates", "product_rate_voids", "product_rate_confirmations")]
    assert kept == [2, 1, 1]
    assert make(pg, biz, code="gone-1")["code"] == "gone-1"  # the code is free again
    assert "product.deleted" in audit_actions(pg, biz)


def test_a_used_product_can_be_archived_but_not_deleted(shop):
    """AC3-9 with mark_used, and mark_used counts one product on two lines once."""
    pg, biz = shop
    p = make(pg, biz)
    alice = user_id(pg.owner, "alice")
    with pg.app_rw.begin() as c:
        ctx(c, alice, biz)
        mark_used(c, [uuid.UUID(p["id"]), uuid.UUID(p["id"])])
    r = pg.client.delete(url(biz, f"/{p['id']}"), headers={**as_user("alice"), "If-Match": "1"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "product_in_use"
    got = pg.client.get(url(biz, f"/{p['id']}"), headers=as_user("alice")).json()
    assert got["in_use"] is True and got["version"] == 1  # mark_used doesn't bump version
    assert post(pg, url(biz, f"/{p['id']}/archive")).status_code == 200


def test_delete_and_finalize_serialise_on_the_row_lock(shop):
    """AC3-20, both orders, two connections."""
    pg, biz = shop
    alice = user_id(pg.owner, "alice")
    # Delete first: mark_used then raises product_deleted.
    first = make(pg, biz, code="ORDER-1")
    assert pg.client.delete(url(biz, f"/{first['id']}"),
                            headers={**as_user("alice"), "If-Match": "1"}).status_code == 204
    from platform_common.errors import Conflict

    with pytest.raises(Conflict) as e, pg.app_rw.begin() as c:
        ctx(c, alice, biz)
        mark_used(c, [uuid.UUID(first["id"])])
    assert e.value.code == "product_deleted"
    # mark_used first, holding its transaction open: the delete waits, then sees it used.
    second = make(pg, biz, code="ORDER-2")
    outcome = {}
    started = threading.Event()
    with pg.app_rw.begin() as c:
        ctx(c, alice, biz)
        mark_used(c, [uuid.UUID(second["id"])])

        def delete():
            started.set()
            outcome["r"] = pg.client.delete(url(biz, f"/{second['id']}"),
                                            headers={**as_user("alice"), "If-Match": "1"})

        t = threading.Thread(target=delete)
        t.start()
        started.wait()
        t.join(timeout=1)
        assert t.is_alive()  # blocked on the row lock until this commits
    t.join()
    assert outcome["r"].status_code == 409 and outcome["r"].json()["error"]["code"] == "product_in_use"


# --- Search, current_rates and the interface ---------------------------------------


def test_search_by_name_fragment_code_prefix_and_exact_barcode(shop):
    """AC3-17 (integration half)."""
    pg, biz = shop
    make(pg, biz, code="SOAP-1", name="Neem soap 100 g", barcode="8901234")
    make(pg, biz, code="OIL-1", name="Coconut oil 1 L")
    make(pg, biz, code="SOAP-2", name="Rose soap", hsn=None)
    h = as_user("alice")

    def codes(query):
        return [i["code"] for i in pg.client.get(url(biz, query), headers=h).json()["items"]]

    assert codes("?q=SOAP") == ["SOAP-1", "SOAP-2"]
    assert codes("?q=conut") == ["OIL-1"]
    assert codes("?q=8901234") == ["SOAP-1"]
    assert codes("?q=890") == []  # barcode is exact
    assert codes("?q=50%25") == []  # a literal %, not a wildcard
    assert codes("?filter=no_hsn") == ["SOAP-2"]
    page = pg.client.get(url(biz, "?limit=2"), headers=h).json()
    assert len(page["items"]) == 2 and page["has_more"] is True
    other = new_business(pg, "bob")
    make(pg, other, sub="bob", code="SOAP-9")
    assert codes("?q=soap") == ["SOAP-1", "SOAP-2"]


def test_list_totals_and_filter_counts_cover_the_callers_business_only(shop):
    """#737: the page says how many rows the whole list has and how many each filter would show; another business's
    products never count."""
    pg, biz = shop
    make(pg, biz, code="SOAP-1", name="Neem soap")
    make(pg, biz, code="SOAP-2", name="Rose soap", hsn=None)
    make(pg, biz, code="OIL-1", name="Coconut oil", hsn=None)
    other = new_business(pg, "bob")
    make(pg, other, sub="bob", code="SOAP-9", hsn=None)
    h = as_user("alice")
    page = pg.client.get(url(biz, "?limit=2"), headers=h).json()
    assert page["rows"] == 3 and page["counts"]["all"] == 3 and page["counts"]["no_hsn"] == 2
    filtered = pg.client.get(url(biz, "?filter=no_hsn&limit=1"), headers=h).json()
    assert filtered["rows"] == 2 and len(filtered["items"]) == 1 and filtered["counts"]["all"] == 3
    searched = pg.client.get(url(biz, "?q=soap"), headers=h).json()
    assert searched["rows"] == 2 and searched["counts"]["no_hsn"] == 1
    past_the_end = pg.client.get(url(biz, "?limit=2&offset=10"), headers=h).json()
    assert past_the_end["items"] == [] and past_the_end["rows"] == 3


def test_the_list_sorts_by_every_column_over_the_whole_list(shop):  # #796
    """Amounts and rates sort as numbers, names ignore case, an empty value is last both ways, equal values keep the
    code order, and another business's products never join the list."""
    pg, biz = shop
    make(pg, biz, code="A", name="rose", hsn="3401", uqc="PCS", sale_rate="100.00", mrp="118.00", rate="18")
    make(pg, biz, code="B", name="Coconut", hsn=None, uqc="BOX", sale_rate="9.50", mrp="1000.00", rate="5")
    exempt = product(code="C", name="Neem", hsn="1513", sale_rate="20.00", mrp="30.00", tax_category="exempt")
    del exempt["rate"]
    assert post(pg, url(biz), exempt).status_code == 201
    make(pg, new_business(pg, "bob"), sub="bob", code="Z", name="Aaa")

    def codes(sort, extra=""):
        r = pg.client.get(url(biz, f"?sort={sort}{extra}"), headers=as_user("alice"))
        assert r.status_code == 200, r.text
        return "".join(i["code"] for i in r.json()["items"])

    assert (codes("name"), codes("-name")) == ("BCA", "ACB")
    assert (codes("hsn"), codes("-hsn")) == ("CAB", "ACB")  # B has no HSN: last both ways
    assert (codes("unit"), codes("-unit")) == ("BAC", "ACB")
    assert (codes("sale_rate"), codes("-sale_rate")) == ("BCA", "ACB")
    assert (codes("mrp"), codes("-mrp")) == ("CAB", "BAC")
    assert (codes("gst_rate"), codes("-gst_rate")) == ("BAC", "ABC")  # C is exempt, no rate: last both ways
    assert codes("-sale_rate", "&q=n") == "CB"  # a search keeps the sort
    assert codes("name", "&filter=no_hsn") == "B"


def test_pages_of_a_sort_never_repeat_or_skip_a_product(shop):  # #796: many equal values
    pg, biz = shop
    for n in range(7):
        make(pg, biz, code=f"P{n}", name="Same", sale_rate="10.00" if n % 2 else "20.00")
    for sort in ("name", "-name", "unit", "sale_rate", "-sale_rate", "gst_rate"):
        def page(limit, offset, by=sort):
            r = pg.client.get(url(biz, f"?sort={by}&limit={limit}&offset={offset}"), headers=as_user("alice"))
            return [i["code"] for i in r.json()["items"]]
        assert page(2, 0) + page(2, 2) + page(2, 4) + page(2, 6) == page(50, 0)
        assert len(set(page(50, 0))) == 7


@pytest.mark.parametrize("sort", ["cost", "--name", "name desc", "p.id;select 1", ""])
def test_an_unknown_sort_is_refused(shop, sort):  # #796
    pg, biz = shop
    for path in ("products", "customers", "stock", "drafts", "documents"):
        r = pg.client.get(f"/api/v1/b/{biz}/{path}", params={"sort": sort}, headers=as_user("alice"))
        assert r.status_code == 422, (path, r.text)


def test_current_rates_on_a_date_for_the_callers_business_only(shop):
    """AC3-19: the date is the caller's, and RLS limits the rows."""
    pg, biz = shop
    p = make(pg, biz, rate="12", valid_from="2025-04-01")
    post(pg, url(biz, f"/{p['id']}/rates"), {"rate": "18", "valid_from": "2025-09-22"})
    other = new_business(pg, "bob")
    make(pg, other, sub="bob")
    alice = user_id(pg.owner, "alice")
    with pg.app_rw.begin() as c:
        ctx(c, alice, biz)
        on = lambda d: [(r.rate, r.valid_from) for r in c.execute(  # noqa: E731
            text("select rate, valid_from from catalog.current_rates(:d)"), {"d": d})]
        assert on(date(2025, 9, 21)) == [(Decimal("12.00"), date(2025, 4, 1))]
        assert on(date(2025, 9, 22)) == [(Decimal("18.00"), date(2025, 9, 22))]
        assert on(date(2025, 3, 31)) == []


def test_the_interface_for_sales(shop):
    pg, biz = shop
    p = make(pg, biz, rate="12", valid_from="2025-04-01")
    post(pg, url(biz, f"/{p['id']}/rates"), {"rate": "18", "valid_from": "2026-10-20"})
    body = product(code="EX-2", tax_category="exempt", hsn=None)
    body.pop("rate")
    ex = post(pg, url(biz), body).json()
    alice = user_id(pg.owner, "alice")
    with pg.app_rw.begin() as c:
        ctx(c, alice, biz)
        line = product_for_line(c, uuid.UUID(p["id"]), TODAY)
        assert (line.rate, line.rate_valid_from, line.rate_changed_within_warning_window) == (
            Decimal("18.00"), date(2026, 10, 20), True)
        assert isinstance(line.sale_rate, Decimal) and line.sale_rate == Decimal("45.50")
        assert product_for_line(c, uuid.UUID(p["id"]), date(2025, 1, 1)).rate is None  # no_rate_on_date
        both = products_for_lines(c, [uuid.UUID(p["id"]), uuid.UUID(ex["id"]), uuid.uuid4()], TODAY)
        assert set(both) == {uuid.UUID(p["id"]), uuid.UUID(ex["id"])}
        assert both[uuid.UUID(ex["id"])].rate is None
        counts = setup_counts(c, TODAY)
        assert (counts.active_products, counts.products_missing_hsn) == (2, 1)
        from platform_common.errors import Deny

        with pytest.raises(Deny):
            product_for_line(c, uuid.uuid4(), TODAY)
    assert TODAY - timedelta(days=7) == date(2026, 10, 20)


def test_the_rate_picker_lists_the_loaded_rates_as_strings(shop):  # refdata GET /gst-rates
    pg, _ = shop
    h = as_user("alice")
    r = pg.client.get("/api/v1/refdata/gst-rates", headers=h)
    assert r.status_code == 200, r.text
    with pg.owner.connect() as c:
        loaded = c.execute(text(
            "select value from refdata.values where key = 'gst.allowed_rates' and valid_from <= :d"
            " and (valid_to is null or :d < valid_to)"), {"d": TODAY}).scalar_one()
    body = r.json()
    assert body["on"] == TODAY.isoformat()
    assert all(isinstance(x, str) for x in body["rates"])
    assert body["rates"] == sorted(loaded.split(","), key=Decimal)  # exactly the row, ascending
    before = pg.client.get("/api/v1/refdata/gst-rates?on=2017-06-30", headers=h).json()
    assert before == {"on": "2017-06-30", "rates": []}
    assert pg.client.get("/api/v1/refdata/gst-rates").status_code == 401


def test_etag_is_the_version_and_a_weak_or_star_if_match_is_stale(shop):  # platform_common.etag
    pg, biz = shop
    h = as_user("alice")
    p = make(pg, biz, code="TAG-1")
    got = pg.client.get(url(biz, f"/{p['id']}"), headers=h)
    assert got.headers["etag"] == '"1"'
    for tag in ('W/"1"', "*"):
        r = pg.client.patch(url(biz, f"/{p['id']}"), json={"name": "x"}, headers={**h, "If-Match": tag})
        assert (r.status_code, r.json()["error"]["code"]) == (409, "stale_record")
    r = pg.client.patch(url(biz, f"/{p['id']}"), json={"name": "x"}, headers={**h, "If-Match": got.headers["etag"]})
    assert r.status_code == 200 and r.headers["etag"] == '"2"'


# --- MRP (#398, D-104): optional, display only --------------------------------------


@pytest.mark.parametrize("missing", [{"mrp": None}, {"mrp": ""}, {"mrp": "  "}, "absent"])
def test_mrp_is_required_on_create(shop, missing):  # D-107
    pg, biz = shop
    body = product()
    if missing == "absent":
        del body["mrp"]
    else:
        body.update(missing)
    r = post(pg, url(biz), body)
    e = r.json()["error"]
    assert (r.status_code, e["code"], e["field"]) == (422, "mrp_required", "mrp")


def test_mrp_is_edited_with_the_version_and_never_cleared(shop):  # D-107
    pg, biz = shop
    h = as_user("alice")
    p = make(pg, biz)
    assert (p["mrp"], p["rate_from_mrp"]) == ("53.69", "45.50")  # 53.69 / 1.18
    pid = p["id"]
    patch = lambda body, v: pg.client.patch(url(biz, f"/{pid}"), json=body, headers={**h, "If-Match": str(v)})  # noqa: E731
    r = patch({"mrp": "100"}, 1)
    assert (r.status_code, r.json()["mrp"], r.json()["rate_from_mrp"], r.json()["version"]) == (200, "100.00", "84.75", 2)
    r = patch({"mrp": " 59.5 "}, 2)
    assert (r.json()["mrp"], r.json()["version"]) == ("59.50", 3)
    assert patch({"mrp": "59.50"}, 3).json()["version"] == 3  # the same value is no change
    for blank in ("", None):
        r = patch({"mrp": blank}, 3)
        assert (r.status_code, r.json()["error"]["code"]) == (422, "mrp_required")
    assert patch({"name": "Neem soap 125 g"}, 3).json()["mrp"] == "59.50"  # an edit without mrp keeps it
    assert patch({"mrp": "1"}, 3).status_code == 409  # a stale version, as for every edit
    created = make(pg, biz, code="SOAP-2", mrp="75.25")
    assert created["mrp"] == "75.25"
    listed = {i["code"]: i["mrp"] for i in pg.client.get(url(biz), headers=h).json()["items"]}
    assert listed == {"SOAP-1": "59.50", "SOAP-2": "75.25"}
    with pg.owner.connect() as c:
        saved = c.execute(text("select mrp from catalog.products where id = :p"), {"p": created["id"]}).scalar_one()
        fields = c.execute(text("select data->'fields' from platform.audit_log where business_id = :b"
                                " and action = 'product.updated' order by at, id"), {"b": biz}).scalars().all()
    assert isinstance(saved, Decimal) and saved == Decimal("75.25")
    assert fields == [["mrp"], ["mrp"], ["name"]]  # audited like any edit, with the field name only


@pytest.mark.parametrize(("mrp", "rate", "category", "expected"), [
    ("100", "18", "taxable", "84.75"),     # Pankaj's example: 100 / 1.18 = 84.7457...
    ("413", "18", "taxable", "350.00"),
    ("105", "5", "taxable", "100.00"),
    ("100", "0.25", "taxable", "99.75"),   # 99.7506...
    ("62.50", None, "nil_rated", "62.50"),  # no GST: the rate is the MRP
])
def test_rate_from_mrp_is_mrp_over_one_plus_gst_rounded_half_up(mrp, rate, category, expected):
    from app.modules.catalog.interface import rate_from_mrp
    got = rate_from_mrp(Decimal(mrp), category, None if rate is None else Decimal(rate))
    assert str(got) == expected
    assert rate_from_mrp(None, category, Decimal("18")) is None
    assert rate_from_mrp(Decimal(mrp), "taxable", None) is None  # a taxable product with no rate on the day
    assert rate_from_mrp(Decimal(mrp), category, Decimal("18"), has_cess=True) is None  # the MRP also holds the cess


@pytest.mark.parametrize("bad", ["-1", "12.345", "abc", "1e3", "1234567890123", " . "])
def test_a_bad_mrp_is_refused(shop, bad):
    pg, biz = shop
    r = post(pg, url(biz), product(mrp=bad))
    e = r.json()["error"]
    assert (r.status_code, e["code"], e["field"]) == (422, "mrp_invalid", "mrp")
    p = make(pg, biz)
    r = pg.client.patch(url(biz, f"/{p['id']}"), json={"mrp": bad}, headers={**as_user("alice"), "If-Match": "1"})
    assert (r.status_code, r.json()["error"]["code"]) == (422, "mrp_invalid")


def test_an_mrp_as_a_json_number_is_refused(shop):  # AC3-15: money is a decimal string
    pg, biz = shop
    r = post(pg, url(biz), product(mrp=60.5))
    assert r.status_code == 422


def test_the_database_refuses_a_negative_mrp(shop):
    pg, biz = shop
    p = make(pg, biz)
    with pytest.raises(DBAPIError) as e, pg.owner.begin() as c:
        c.execute(text("update catalog.products set mrp = -1 where id = :p"), {"p": p["id"]})
    assert e.value.orig.sqlstate == "23514"


def test_another_business_cant_read_or_set_mrp(shop):
    pg, biz = shop
    other = new_business(pg, "bob")
    theirs = make(pg, other, sub="bob", mrp="80")
    r = pg.client.patch(url(biz, f"/{theirs['id']}"), json={"mrp": "1"}, headers={**as_user("alice"), "If-Match": "1"})
    assert r.status_code == 404
    assert pg.client.get(url(biz, f"/{theirs['id']}"), headers=as_user("alice")).status_code == 404
    assert pg.client.get(url(biz), headers=as_user("alice")).json()["items"] == []
    assert pg.client.get(url(other), headers=as_user("alice")).status_code == 404
    got = pg.client.get(url(other, f"/{theirs['id']}"), headers=as_user("bob")).json()
    assert (got["mrp"], got["version"]) == ("80.00", 1)


def test_one_answer_names_every_bad_field(shop):
    """#837: an empty form gets all its problems at once, each on its field; the first is also the error itself."""
    pg, biz = shop
    r = post(pg, url(biz), product(code="", name="", uqc="", mrp="") | {"rate": None})
    assert r.status_code == 422, r.text
    error = r.json()["error"]
    fields = [e["field"] for e in error["errors"]]
    assert {"code", "name", "uqc", "mrp", "rate"} <= set(fields), fields
    assert error["field"] == fields[0] and error["code"] == error["errors"][0]["code"]
    one = post(pg, url(biz), product(code="bad code!"))
    assert one.json()["error"]["field"] == "code" and "errors" not in one.json()["error"]  # one problem: as before


def test_a_request_with_several_type_errors_names_each(shop):
    """#837: the framework's own checks (wrong types) also come back together."""
    pg, biz = shop
    r = post(pg, url(biz), product(tax_category="soap", has_cess="maybe"))
    assert r.status_code == 422
    assert {e["field"] for e in r.json()["error"]["errors"]} >= {"tax_category", "has_cess"}
