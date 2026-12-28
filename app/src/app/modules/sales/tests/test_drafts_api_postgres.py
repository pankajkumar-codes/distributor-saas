"""Invoice draft routes (LLD-4 §9; AC4-15): create, read, list, PUT with If-Match, delete.

Made-up data. Skipped unless PG_ADMIN_URL points at a disposable server.
"""

import uuid

import pytest
from sqlalchemy import text

from .conftest import PG_ADMIN_URL, as_user, new_business, scalar, seed_member

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")

GSTIN = "27AAPFU0939F1ZV"  # gstin.md's cited example


@pytest.fixture()
def shop(pg):
    biz = new_business(pg, "alice")
    for sub, role in (("bill", "billing"), ("cathy", "ca"), ("adam", "admin")):
        seed_member(pg, biz, sub, role)
    other = new_business(pg, "bob")
    return pg, biz, other


def h(sub="alice", **extra):
    return {**as_user(sub), **extra}


def make_product(pg, biz, code="SOAP-1", sub="alice", **extra):
    body = {"code": code, "name": "Neem soap", "hsn": "3401", "uqc": "PCS", "sale_rate": "45.50", "mrp": "53.69",
            "tax_category": "taxable", "rate": {"rate": "18", "valid_from": "2026-04-01"}, **extra}
    r = pg.client.post(f"/api/v1/b/{biz}/products", json=body, headers=h(sub, **{"Idempotency-Key": uuid.uuid4().hex}))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def make_customer(pg, biz, name="Sharma Stores", sub="alice"):
    body = {"name": name, "gstin": GSTIN, "billing": {"line1": "12 MG Road", "city": "Pune", "pin": "411001"}}
    r = pg.client.post(f"/api/v1/b/{biz}/customers", json=body, headers=h(sub, **{"Idempotency-Key": uuid.uuid4().hex}))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def bare(d):
    return {k: v for k, v in d.items() if k not in ("computation", "computed_at")}  # a read checks again, so it stamps its own time


def draft_body(product, **extra):
    return {"lines": [{"product_id": product, "quantity": "2.500"}], **extra}


def create(pg, biz, body, sub="alice", key=None):
    return pg.client.post(f"/api/v1/b/{biz}/drafts", json=body, headers=h(sub, **{"Idempotency-Key": key or uuid.uuid4().hex}))


def put(pg, biz, d, body, version=None, sub="alice"):
    v = d["version"] if version is None else version
    return pg.client.put(f"/api/v1/b/{biz}/drafts/{d['id']}", json=body, headers=h(sub, **{"If-Match": str(v)}))


def test_create_then_read_with_money_as_strings(shop):
    pg, biz, _ = shop
    p, c = make_product(pg, biz), make_customer(pg, biz)
    r = create(pg, biz, draft_body(p, customer_id=c, invoice_discount="10", charges=[{"label": "Freight", "amount": "150"}]))
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["version"] == 1 and d["invoice_discount"] == "10.00" and d["charges"] == [{"label": "Freight", "amount": "150.00"}]
    assert d["lines"][0] | {"id": None} == {"id": None, "line_no": 1, "product_id": p, "quantity": "2.500",
                                            "unit_price": "45.50", "discount_kind": None, "discount_value": None}
    assert d["bill_to"]["name"] == "Sharma Stores" and d["bill_to"]["state_code"] == "27"
    got = pg.client.get(f"/api/v1/b/{biz}/drafts/{d['id']}", headers=h("bill"))
    assert got.status_code == 200 and bare(got.json()) == bare(d)


def test_etag_carries_the_version_and_a_weak_tag_is_stale(shop):  # platform_common.etag
    pg, biz, _ = shop
    p = make_product(pg, biz)
    made = create(pg, biz, draft_body(p))
    assert made.headers["etag"] == '"1"'
    d = made.json()
    got = pg.client.get(f"/api/v1/b/{biz}/drafts/{d['id']}", headers=h())
    assert got.headers["etag"] == '"1"'
    for tag in ('W/"1"', "*"):  # strong comparison only, and a blind write is refused
        r = pg.client.put(f"/api/v1/b/{biz}/drafts/{d['id']}", json=draft_body(p), headers=h(**{"If-Match": tag}))
        assert (r.status_code, r.json()["error"]["code"]) == (409, "stale_record")
    r = pg.client.put(f"/api/v1/b/{biz}/drafts/{d['id']}", json=draft_body(p), headers=h(**{"If-Match": '"1"'}))
    assert r.status_code == 200 and r.headers["etag"] == '"2"'
    assert pg.client.put(f"/api/v1/b/{biz}/drafts/{d['id']}", json=draft_body(p, kind="credit_note"),
                         headers=h(**{"If-Match": '"2"'})).status_code == 422


def test_too_many_lines_or_charges_are_refused(shop):
    pg, biz, _ = shop
    p = make_product(pg, biz)
    charges = [{"label": f"C{i}", "amount": "1"} for i in range(21)]
    r = create(pg, biz, draft_body(p, charges=charges))
    assert r.status_code == 422
    lines = [{"product_id": p, "quantity": "1"}] * 201
    assert create(pg, biz, {"lines": lines}).status_code == 422


def test_the_ex_works_flag_is_saved_and_defaults_off(shop):
    pg, biz, _ = shop
    p = make_product(pg, biz)
    d = create(pg, biz, draft_body(p)).json()
    assert d["customer_collects"] is False
    assert put(pg, biz, d, draft_body(p, customer_collects=True)).json()["customer_collects"] is True
    assert create(pg, biz, draft_body(p, customer_collects="yes")).status_code == 422


def test_a_json_number_or_bad_decimal_is_refused(shop):
    pg, biz, _ = shop
    p = make_product(pg, biz)
    for body in (
        {"lines": [{"product_id": p, "quantity": 2}]},
        {"lines": [{"product_id": p, "quantity": "2", "unit_price": 45.5}]},
        {"lines": [{"product_id": p, "quantity": "2", "unit_price": "45.555"}]},
        {"lines": [{"product_id": p, "quantity": "0"}]},
        {"lines": [{"product_id": p, "quantity": "1", "unit_price": "-1"}]},
        {"lines": [{"product_id": p, "quantity": "1", "discount_kind": "percent", "discount_value": "101"}]},
        {"lines": [{"product_id": p, "quantity": "1", "discount_kind": "percent"}]},
        {"invoice_discount": 5},
    ):
        assert create(pg, biz, body).status_code == 422, body
    assert scalar(pg.owner, "select count(*) from sales.drafts") == 0


def test_float_noise_never_reaches_the_stored_amount(shop):
    pg, biz, _ = shop
    p = make_product(pg, biz)
    d = create(pg, biz, draft_body(p, invoice_discount="0.10")).json()
    assert d["invoice_discount"] == "0.10"
    assert str(scalar(pg.owner, "select invoice_discount from sales.drafts")) == "0.10"


def test_the_buyer_is_a_customer_or_a_cash_sale_never_both(shop):
    pg, biz, other = shop
    p, c = make_product(pg, biz), make_customer(pg, biz)
    both = create(pg, biz, draft_body(p, customer_id=c, cash_buyer={"state_code": "27"}))
    assert both.status_code == 422 and both.json()["error"]["code"] == "buyer_ambiguous"
    cash = create(pg, biz, draft_body(p, cash_buyer={"name": "Walk-in", "state_code": "27"}))
    assert cash.status_code == 201 and cash.json()["cash_buyer"]["state_code"] == "27"
    assert create(pg, biz, draft_body(p, cash_buyer={"state_code": "99"})).status_code == 422
    foreign = make_customer(pg, other, sub="bob")
    r = create(pg, biz, draft_body(p, customer_id=foreign))
    assert r.status_code == 422 and r.json()["error"]["code"] == "customer_not_found"


def test_another_businesss_product_is_not_found(shop):
    pg, biz, other = shop
    theirs = make_product(pg, other, sub="bob")
    r = create(pg, biz, draft_body(theirs))
    assert r.status_code == 422 and r.json()["error"]["code"] == "product_not_found"


def test_create_is_idempotent_per_key_and_refuses_a_different_request(shop):
    pg, biz, _ = shop
    p = make_product(pg, biz)
    a = create(pg, biz, draft_body(p), key="k1")
    b = create(pg, biz, draft_body(p), key="k1")
    assert a.status_code == b.status_code == 201 and a.json()["id"] == b.json()["id"]
    assert scalar(pg.owner, "select count(*) from sales.drafts") == 1
    c = create(pg, biz, draft_body(p, invoice_discount="1"), key="k1")
    assert c.status_code == 409 and c.json()["error"]["code"] == "idempotency_mismatch"


def test_put_replaces_the_whole_draft_under_if_match(shop):
    pg, biz, _ = shop
    p, q = make_product(pg, biz), make_product(pg, biz, "SOAP-2")
    d = create(pg, biz, draft_body(p)).json()
    r = put(pg, biz, d, {"lines": [{"product_id": q, "quantity": "1", "discount_kind": "amount", "discount_value": "5"}]})
    assert r.status_code == 200, r.text
    new = r.json()
    assert new["version"] == 2 and [ln["product_id"] for ln in new["lines"]] == [q]
    assert new["lines"][0]["discount_value"] == "5.00"
    stale = put(pg, biz, d, draft_body(p))  # still version 1
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "stale_record"
    assert put(pg, biz, new, draft_body(p), version="x").status_code == 409
    none = pg.client.put(f"/api/v1/b/{biz}/drafts/{d['id']}", json=draft_body(p), headers=h())
    assert none.status_code == 422 and none.json()["error"]["code"] == "if_match_required"
    assert pg.client.get(f"/api/v1/b/{biz}/drafts/{d['id']}", headers=h()).json()["lines"][0]["product_id"] == q


def test_a_failed_put_leaves_the_draft_as_it_was(shop):
    pg, biz, _ = shop
    p = make_product(pg, biz)
    d = create(pg, biz, draft_body(p)).json()
    assert put(pg, biz, d, {"lines": [{"product_id": p, "quantity": "nope"}]}).status_code == 422
    assert bare(pg.client.get(f"/api/v1/b/{biz}/drafts/{d['id']}", headers=h()).json()) == bare(d)


def test_list_filters_by_buyer_name_and_pages(shop):
    pg, biz, _ = shop
    p = make_product(pg, biz)
    create(pg, biz, draft_body(p, customer_id=make_customer(pg, biz, "Sharma Stores")))
    create(pg, biz, draft_body(p, customer_id=make_customer(pg, biz, "Gupta Traders")))
    r = pg.client.get(f"/api/v1/b/{biz}/drafts?q=sharm&kind=invoice", headers=h())
    assert [d["bill_to"]["name"] for d in r.json()["items"]] == ["Sharma Stores"]
    assert r.json()["items"][0]["lines"] == []
    both = pg.client.get(f"/api/v1/b/{biz}/drafts?limit=1", headers=h()).json()
    assert len(both["items"]) == 1 and both["has_more"] is True


def test_the_list_sorts_by_every_column_and_pages_with_an_offset(shop):  # #796
    from decimal import Decimal

    pg, biz, _ = shop
    p = make_product(pg, biz)
    big = {"lines": [{"product_id": p, "quantity": "100"}]}
    made = {
        "sharma": create(pg, biz, draft_body(p, customer_id=make_customer(pg, biz, "sharma"), doc_date="2026-11-02")),
        "cash": create(pg, biz, {**big, "cash_buyer": {"state_code": "27"}, "doc_date": "2026-11-01"}),
        "none": create(pg, biz, {}),
    }
    assert [r.status_code for r in made.values()] == [201] * 3, [r.text for r in made.values()]
    key = {r.json()["id"]: k for k, r in made.items()}

    def page(**params):
        r = pg.client.get(f"/api/v1/b/{biz}/drafts", params=params, headers=h())
        assert r.status_code == 200, r.text
        return r.json()

    def order(sort, **params):
        return [key[d["id"]] for d in page(sort=sort, **params)["items"]]

    assert order("buyer") == ["cash", "sharma", "none"]  # "Cash sale"; no buyer yet is last both ways
    assert order("-buyer") == ["sharma", "cash", "none"]
    assert order("doc_date") == ["cash", "sharma", "none"]
    assert order("-doc_date") == ["sharma", "cash", "none"]
    assert order("updated_at") == ["sharma", "cash", "none"]
    assert order("-updated_at") == ["none", "cash", "sharma"]
    totals = [Decimal(d["total"]) for d in page(sort="total")["items"] if d["total"] is not None]
    assert totals == sorted(totals)
    assert order("-total")[0] == "cash"
    ready = [d["ready"] for d in page(sort="status")["items"]]
    assert ready == sorted(ready, reverse=True)
    assert order("-buyer", limit=1, offset=1) == ["cash"]
    assert [key[d["id"]] for d in page(limit=2, offset=1)["items"]] == ["cash", "sharma"]  # the usual order too
    assert page(sort="buyer", limit=1)["next_cursor"] is None
    cursor = page(limit=1)["next_cursor"]
    for extra in ({"sort": "buyer"}, {"offset": 1}):
        r = pg.client.get(f"/api/v1/b/{biz}/drafts", params={"cursor": cursor, **extra}, headers=h())
        assert (r.status_code, r.json()["error"]["code"]) == (422, "cursor_with_sort")


def test_delete_needs_the_current_version_and_removes_lines(shop):
    pg, biz, _ = shop
    d = create(pg, biz, draft_body(make_product(pg, biz))).json()
    url = f"/api/v1/b/{biz}/drafts/{d['id']}"
    assert pg.client.delete(url, headers=h(**{"If-Match": "9"})).status_code == 409
    assert pg.client.delete(url, headers=h(**{"If-Match": "1"})).status_code == 204
    assert pg.client.get(url, headers=h()).status_code == 404
    assert scalar(pg.owner, "select count(*) from sales.draft_lines") == 0
    actions = [r[0] for r in pg.owner.connect().execute(text("select action from platform.audit_log")).all()]
    assert {"draft.created", "draft.deleted"} <= set(actions)


def test_credit_note_drafts_wait_for_their_slice(shop):
    pg, biz, _ = shop
    r = create(pg, biz, {"kind": "credit_note"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "kind_unsupported"


def test_roles_and_tenants(shop):
    pg, biz, other = shop
    d = create(pg, biz, draft_body(make_product(pg, biz))).json()
    url = f"/api/v1/b/{biz}/drafts/{d['id']}"
    assert create(pg, biz, {}, sub="bill").status_code == 201
    assert create(pg, biz, {}, sub="adam").status_code == 201
    # drafts are unfinished work: the CA sees invoices only once finalized (LLD-4 §9,
    # documents.create on every draft route); a role denial is the unknown-ID 404 (LLD-0)
    assert pg.client.get(url, headers=h("cathy")).status_code == 404
    listed = pg.client.get(f"/api/v1/b/{biz}/drafts", headers=h("cathy"))
    assert (listed.status_code, listed.json()["error"]["code"]) == (404, "not_found")
    assert create(pg, biz, {}, sub="cathy").status_code == 404
    assert put(pg, biz, d, {}, sub="cathy").status_code == 404
    assert pg.client.delete(url, headers=h("cathy", **{"If-Match": "1"})).status_code == 404
    # bob is not a member of biz; and biz's draft id under bob's own business is unknown
    assert pg.client.get(url, headers=h("bob")).status_code == 404
    assert pg.client.get(f"/api/v1/b/{other}/drafts/{d['id']}", headers=h("bob")).status_code == 404
    assert pg.client.get(f"/api/v1/b/{other}/drafts", headers=h("bob")).json()["items"] == []
    assert put(pg, other, d, {}, sub="bob").status_code == 404


def test_a_save_returns_the_computation(shop):
    from decimal import Decimal as D

    pg, biz, _ = shop
    p = make_product(pg, biz, hsn="340120")
    other_state = create(pg, biz, draft_body(p, cash_buyer={"name": "Walk-in", "state_code": "27"})).json()
    c = other_state["computation"]
    assert c["is_inter_state"] is True and c["supply_class"] == "B2CS" and c["method_version"]
    assert D(c["taxable_total"]) == D("113.75") and c["cgst_total"] == "0.00"
    assert c["igst_total"] == "20.48"
    assert D(c["doc_total"]) == D(c["taxable_total"]) + D(c["igst_total"]) + D(c["round_off"])
    assert c["lines"][0]["taxes"][0]["component"] == "IGST" and c["blocks"] == []
    same_state = create(pg, biz, draft_body(p, cash_buyer={"state_code": "19"})).json()["computation"]
    assert same_state["is_inter_state"] is False and same_state["igst_total"] == "0.00"
    assert D(same_state["cgst_total"]) == D(same_state["sgst_total"]) > 0
    # a read checks the draft again (below); the list still does not compute
    read = pg.client.get(f"/api/v1/b/{biz}/drafts/{other_state['id']}", headers=h()).json()
    assert read["computation"] == c and read["version"] == other_state["version"]


def test_reading_a_draft_checks_it_again_so_a_fixed_product_clears_the_block(shop):
    pg, biz, _ = shop
    p = make_product(pg, biz, hsn=None)
    d = create(pg, biz, draft_body(p, cash_buyer={"state_code": "19"})).json()
    assert d["ready"] is False and [b["code"] for b in d["computation"]["blocks"]] == ["hsn_missing"]
    fixed = pg.client.patch(f"/api/v1/b/{biz}/products/{p}", json={"hsn": "340120"}, headers=h(**{"If-Match": "1"}))
    assert fixed.status_code == 200, fixed.text
    read = pg.client.get(f"/api/v1/b/{biz}/drafts/{d['id']}", headers=h())
    assert read.status_code == 200 and read.headers["ETag"] == pg.client.get(f"/api/v1/b/{biz}/drafts/{d['id']}", headers=h()).headers["ETag"]
    got = read.json()
    assert got["version"] == d["version"] and got["updated_at"] == d["updated_at"]  # not a user edit
    assert got["computation"]["blocks"] == [] and got["ready"] is True
    listed = pg.client.get(f"/api/v1/b/{biz}/drafts", headers=h()).json()["items"][0]
    assert listed["ready"] is True


def test_an_incomplete_draft_saves_with_blocks_not_an_error(shop):
    pg, biz, _ = shop
    d = create(pg, biz, draft_body(make_product(pg, biz, hsn="340120"))).json()  # no buyer yet
    assert d["computation"]["supply_class"] is None
    assert "buyer_state_missing" in [b["code"] for b in d["computation"]["blocks"]]
    saved = put(pg, biz, d, {"cash_buyer": {"state_code": "27"}, "lines": draft_body(make_product(pg, biz, "S2", hsn="340120"))["lines"]})
    assert saved.status_code == 200 and saved.json()["computation"]["blocks"] == []


def test_amounts_that_cannot_be_computed_are_a_422_and_change_nothing(shop):
    pg, biz, _ = shop
    p = make_product(pg, biz, hsn="340120")
    d = create(pg, biz, draft_body(p, cash_buyer={"state_code": "27"})).json()
    too_much = draft_body(p, cash_buyer={"state_code": "27"}, invoice_discount="1000")
    r = put(pg, biz, d, too_much)
    assert r.status_code == 422, r.text
    assert pg.client.get(f"/api/v1/b/{biz}/drafts/{d['id']}", headers=h()).json()["version"] == 1
    assert create(pg, biz, too_much).status_code == 422
    assert scalar(pg.owner, "select count(*) from sales.drafts") == 1


def test_a_customer_deleted_after_the_draft_was_saved_is_customer_not_found_on_save(shop):
    pg, biz, _ = shop
    p, c = make_product(pg, biz, hsn="340120"), make_customer(pg, biz)
    d = create(pg, biz, draft_body(p, customer_id=c)).json()
    cu = pg.client.get(f"/api/v1/b/{biz}/customers/{c}", headers=h()).json()
    gone = pg.client.delete(f"/api/v1/b/{biz}/customers/{c}", headers=h(**{"If-Match": str(cu["version"])}))
    assert gone.status_code == 204
    r = put(pg, biz, d, draft_body(p, customer_id=c))
    assert r.status_code == 422 and r.json()["error"]["code"] == "customer_not_found"


def test_a_draft_whose_customer_was_deleted_can_still_be_opened_to_change_the_buyer(shop):
    pg, biz, _ = shop
    p, c = make_product(pg, biz, hsn="340120"), make_customer(pg, biz)
    d = create(pg, biz, draft_body(p, customer_id=c)).json()
    cu = pg.client.get(f"/api/v1/b/{biz}/customers/{c}", headers=h()).json()
    assert pg.client.delete(f"/api/v1/b/{biz}/customers/{c}", headers=h(**{"If-Match": str(cu["version"])})).status_code == 204
    r = pg.client.get(f"/api/v1/b/{biz}/drafts/{d['id']}", headers=h())
    assert r.status_code == 200 and r.json()["computation"] is None and r.json()["version"] == d["version"]
    other = make_customer(pg, biz, name="Das Traders")
    assert put(pg, biz, r.json(), draft_body(p, customer_id=other)).status_code == 200


# -- Delivery and place of supply on the draft (LLD-4 §3.1: case B and G16) -------------------

KOLKATA = {"name": "Das Warehousing", "line1": "4 Strand Road", "line2": None, "city": "Kolkata", "pin": "700001",
           "state_code": "19"}


def test_case_b_goods_sent_to_a_third_party_take_the_customers_gstin_state(shop):
    pg, biz, _ = shop  # the business is in 19, the customer's GSTIN in 27
    p, c = make_product(pg, biz, hsn="340120"), make_customer(pg, biz)
    own = create(pg, biz, draft_body(p, customer_id=c, ship_to=KOLKATA)).json()
    assert own["ship_to"] == KOLKATA and own["ship_to_third_party"] is False
    assert (own["computation"]["pos_state_code"], own["computation"]["is_inter_state"]) == ("19", False)  # case A
    sent = create(pg, biz, draft_body(p, customer_id=c, ship_to=KOLKATA, ship_to_third_party=True)).json()
    c_b = sent["computation"]
    assert (c_b["computed_pos"], c_b["pos_state_code"], c_b["is_inter_state"]) == ("27", "27", True)
    assert c_b["igst_total"] != "0.00" and c_b["blocks"] == []
    got = pg.client.get(f"/api/v1/b/{biz}/drafts/{sent['id']}", headers=h()).json()
    assert (got["ship_to"], got["ship_to_third_party"]) == (KOLKATA, True)
    # Without its own ship-to the draft takes the customer's delivery address again.
    back = put(pg, biz, sent, draft_body(p, customer_id=c)).json()
    assert back["ship_to"]["state_code"] == "27" and back["ship_to_third_party"] is False


@pytest.mark.parametrize(("extra", "code", "field"), [
    ({"cash_buyer": {"state_code": "27"}, "ship_to": KOLKATA}, "third_party_needs_customer", "ship_to_third_party"),
    ({"customer": True}, "ship_to_required", "ship_to"),
    ({"customer": True, "ship_to": KOLKATA, "customer_collects": True}, "ship_to_conflict", "ship_to_third_party"),
    ({"customer": True, "ship_to": {**KOLKATA, "pin": "012345"}}, "pin_invalid", "ship_to.pin"),
    ({"customer": True, "ship_to": {**KOLKATA, "state_code": " "}}, "state_code_required", "ship_to.state_code"),
    ({"customer": True, "ship_to": {**KOLKATA, "state_code": "99"}}, "state_code_unknown", "ship_to.state_code"),
])
def test_a_third_party_ship_to_is_checked(shop, extra, code, field):
    pg, biz, _ = shop
    p = make_product(pg, biz, hsn="340120")
    if extra.pop("customer", False):
        extra["customer_id"] = make_customer(pg, biz)
    r = create(pg, biz, draft_body(p, ship_to_third_party=True, **extra))
    assert (r.status_code, r.json()["error"]["code"], r.json()["error"]["field"]) == (422, code, field), r.text
    assert scalar(pg.owner, "select count(*) from sales.drafts") == 0


def test_a_pos_override_replaces_the_computed_pos_and_needs_a_reason(shop):
    pg, biz, _ = shop
    p, c = make_product(pg, biz, hsn="340120"), make_customer(pg, biz)
    d = create(pg, biz, draft_body(p, customer_id=c, pos_override="19", pos_override_reason="  Goods handed over in Kolkata ")).json()
    assert (d["pos_override"], d["pos_override_reason"]) == ("19", "Goods handed over in Kolkata")
    comp = d["computation"]
    assert (comp["computed_pos"], comp["pos_state_code"], comp["is_inter_state"]) == ("27", "19", False)
    assert comp["igst_total"] == "0.00" and comp["blocks"] == []
    # No reason: refused, as the table's check would (the reason goes on the invoice's audit trail).
    for blank in (None, "   "):
        no_reason = put(pg, biz, d, draft_body(p, customer_id=c, pos_override="19", pos_override_reason=blank))
        err = no_reason.json()["error"]
        assert (no_reason.status_code, err["code"], err["field"]) == (422, "pos_override_reason_missing", "pos_override_reason")
    # A reason without an override has nothing to explain and isn't kept.
    cleared = put(pg, biz, d, draft_body(p, customer_id=c, pos_override_reason="left over")).json()
    assert (cleared["pos_override"], cleared["pos_override_reason"]) == (None, None)
    assert cleared["computation"]["pos_state_code"] == "27"


@pytest.mark.parametrize(("pos", "code"), [("96", "pos_other_country_unsupported"), ("99", "state_code_unknown")])
def test_a_pos_override_must_be_an_indian_state_code(shop, pos, code):
    pg, biz, _ = shop
    p = make_product(pg, biz, hsn="340120")
    d = create(pg, biz, draft_body(p, cash_buyer={"state_code": "27"})).json()
    r = put(pg, biz, d, draft_body(p, cash_buyer={"state_code": "27"}, pos_override=pos, pos_override_reason="x"))
    assert (r.status_code, r.json()["error"]["code"], r.json()["error"]["field"]) == (422, code, "pos_override")
    assert pg.client.get(f"/api/v1/b/{biz}/drafts/{d['id']}", headers=h()).json()["version"] == 1


def test_money_output_never_rounds_silently():
    from decimal import Decimal as D
    from decimal import Inexact, InvalidOperation

    from app.modules.sales.api import _m

    assert _m(D("5")) == "5.00" and _m(D("113.750")) == "113.75"
    with pytest.raises(Inexact):
        _m(D("20.475"))
    with pytest.raises(InvalidOperation):  # too many digits for the paise quantize
        _m(D("1e40"))


# -- The draft list (S5-a): stored totals, the ready filter, cursor paging ---------------------

def listing(pg, biz, query=""):
    r = pg.client.get(f"/api/v1/b/{biz}/drafts{query}", headers=h())
    assert r.status_code == 200, r.text
    return r.json()


def test_the_list_shows_each_drafts_total_and_readiness_from_its_last_save(shop):
    pg, biz, _ = shop
    p = make_product(pg, biz, hsn="340120")
    ready = create(pg, biz, draft_body(p, cash_buyer={"state_code": "27"})).json()
    blocked = create(pg, biz, draft_body(p)).json()  # no buyer yet: buyer_state_missing
    assert (ready["total"], ready["ready"]) == (ready["computation"]["doc_total"], True)
    assert blocked["ready"] is False and blocked["computed_at"]
    items = {d["id"]: d for d in listing(pg, biz)["items"]}
    assert (items[ready["id"]]["total"], items[ready["id"]]["ready"]) == (ready["total"], True)
    assert items[blocked["id"]]["ready"] is False
    assert [d["id"] for d in listing(pg, biz, "?ready=true")["items"]] == [ready["id"]]
    assert [d["id"] for d in listing(pg, biz, "?ready=false")["items"]] == [blocked["id"]]
    # a save keeps the new figures; version and updated_at are the save's own, not bumped again
    fixed = put(pg, biz, blocked, draft_body(p, cash_buyer={"state_code": "19"})).json()
    assert (fixed["version"], fixed["ready"]) == (2, True)
    assert [d["id"] for d in listing(pg, biz, "?ready=false")["items"]] == []


def test_a_draft_saved_before_totals_were_kept_lists_with_nulls_and_as_not_ready(shop):
    pg, biz, _ = shop
    d = create(pg, biz, draft_body(make_product(pg, biz, hsn="340120"), cash_buyer={"state_code": "27"})).json()
    pg.owner.connect().execute(text("update sales.drafts set total = null, block_count = null, computed_at = null,"
                                    " computed_method = null")).connection.commit()
    [row] = listing(pg, biz)["items"]
    assert (row["id"], row["total"], row["ready"], row["computed_at"]) == (d["id"], None, None, None)
    assert listing(pg, biz, "?ready=true")["items"] == []
    assert [x["id"] for x in listing(pg, biz, "?ready=false")["items"]] == [d["id"]]


def test_cursor_paging_neither_repeats_nor_skips_when_a_draft_is_saved_meanwhile(shop):
    pg, biz, _ = shop
    p = make_product(pg, biz, hsn="340120")
    made = [create(pg, biz, draft_body(p, cash_buyer={"state_code": "27"})).json() for _ in range(5)]
    first = listing(pg, biz, "?limit=2")
    assert [d["id"] for d in first["items"]] == [made[4]["id"], made[3]["id"]]
    assert first["has_more"] is True and first["next_cursor"]
    # made[0] is saved again: it moves to the top, behind the cursor, and is not shown twice
    put(pg, biz, made[0], draft_body(p, cash_buyer={"state_code": "19"}))
    seen, page = [d["id"] for d in first["items"]], first
    while page["next_cursor"]:
        page = listing(pg, biz, f"?limit=2&cursor={page['next_cursor']}")
        seen += [d["id"] for d in page["items"]]
    assert seen == [made[i]["id"] for i in (4, 3, 2, 1)]
    assert page["has_more"] is False and page["next_cursor"] is None


@pytest.mark.parametrize("bad", ["nope", "bm90LWEtY3Vyc29y", "MjAyNi0xMS0wOVQwODowMDowMHwx"])
def test_a_bad_cursor_is_a_422(shop, bad):
    pg, biz, _ = shop
    r = pg.client.get(f"/api/v1/b/{biz}/drafts?cursor={bad}", headers=h())
    assert (r.status_code, r.json()["error"]["code"], r.json()["error"]["field"]) == (422, "cursor_invalid", "cursor")


def test_mrp_never_changes_the_line_tax_or_totals(shop):  # #398, D-104: MRP is display only
    pg, biz, _ = shop
    p, c = make_product(pg, biz), make_customer(pg, biz)
    d = create(pg, biz, draft_body(p, customer_id=c)).json()
    before = d["computation"]
    r = pg.client.patch(f"/api/v1/b/{biz}/products/{p}", json={"mrp": "999.99"}, headers=h(**{"If-Match": "1"}))
    assert r.status_code == 200 and r.json()["mrp"] == "999.99"
    after = pg.client.get(f"/api/v1/b/{biz}/drafts/{d['id']}", headers=h()).json()["computation"]
    assert after == before
    assert after["taxable_total"] == "113.75" and "999.99" not in str(after)  # 2.5 x 45.50, from the rate


def estimate(pg, biz, body, sub="alice"):
    return pg.client.post(f"/api/v1/b/{biz}/drafts/estimate", json=body, headers=h(sub))


def test_an_estimate_is_the_computation_a_save_would_store_and_stores_nothing(shop):  # #411
    pg, biz, _ = shop
    p, c = make_product(pg, biz, hsn="340120"), make_customer(pg, biz)
    body = draft_body(p, customer_id=c, invoice_discount="5", lines=[{"product_id": p, "quantity": "3", "unit_price": "80",
                                                                       "discount_kind": "amount", "discount_value": "10"}])
    drafts_before = scalar(pg.owner, "select count(*) from sales.drafts")
    audit_before = scalar(pg.owner, "select count(*) from platform.audit_log")
    r = estimate(pg, biz, body)
    assert r.status_code == 200, r.text
    assert scalar(pg.owner, "select count(*) from sales.drafts") == drafts_before
    assert scalar(pg.owner, "select count(*) from platform.audit_log") == audit_before
    saved = create(pg, biz, body).json()["computation"]
    assert r.json() == saved
    assert r.json()["lines"][0]["base"] == "230.00"
    # an incomplete draft gets blocks, not an error; amounts that can't be computed are a 422, as on save
    assert "buyer_state_missing" in [b["code"] for b in estimate(pg, biz, draft_body(p)).json()["blocks"]]
    assert estimate(pg, biz, draft_body(p, cash_buyer={"state_code": "27"}, invoice_discount="1000")).status_code == 422
    assert estimate(pg, biz, draft_body(p, kind="credit_note")).status_code == 422


def test_an_estimate_is_scoped_to_the_business_and_its_editors(shop):  # #411
    pg, biz, other = shop
    p = make_product(pg, biz, hsn="340120")
    theirs = make_product(pg, other, sub="bob")
    assert estimate(pg, biz, draft_body(p), sub="bill").status_code == 200
    # the CA does not see drafts; a non-member gets the unknown-ID 404
    assert estimate(pg, biz, draft_body(p), sub="cathy").status_code == 404
    assert estimate(pg, biz, draft_body(p), sub="bob").status_code == 404
    # bob's own business can't price biz's product, and biz can't use bob's
    r = estimate(pg, other, draft_body(p), sub="bob")
    assert (r.status_code, r.json()["error"]["code"]) == (422, "product_not_found")
    r = estimate(pg, biz, draft_body(theirs))
    assert (r.status_code, r.json()["error"]["code"]) == (422, "product_not_found")


def test_a_blank_rate_is_the_one_the_mrp_implies_and_a_typed_rate_wins(pg):  # D-107
    biz = new_business(pg, "alice")
    cust = make_customer(pg, biz)
    p = make_product(pg, biz, mrp="100.00")  # sale rate 45.50 stays on the product; the MRP decides the line
    body = {"customer_id": cust, "lines": [{"product_id": p, "quantity": "2"}]}
    r = pg.client.post(f"/api/v1/b/{biz}/drafts", json=body, headers=h("alice", **{"Idempotency-Key": uuid.uuid4().hex}))
    assert r.status_code == 201, r.text
    assert r.json()["lines"][0]["unit_price"] == "84.75"  # 100 / 1.18, half up to the paisa
    body["lines"][0]["unit_price"] = "80.00"
    r = pg.client.post(f"/api/v1/b/{biz}/drafts", json=body, headers=h("alice", **{"Idempotency-Key": uuid.uuid4().hex}))
    assert r.json()["lines"][0]["unit_price"] == "80.00"


@pytest.mark.parametrize(
    ("doc_date", "round_off", "total"),
    [("2026-11-25", "0.00", "100.01"), ("2026-11-26", "0.00", "100.01"), ("2026-11-27", "0.00", "100.01")],
)
def test_no_round_off_on_any_date(pg, doc_date, round_off, total):  # D-111 #443 (26 Nov included)
    from decimal import Decimal as D

    biz = new_business(pg, "alice")
    cust = make_customer(pg, biz)
    p = make_product(pg, biz, mrp="100.00")
    body = {"customer_id": cust, "doc_date": doc_date, "lines": [{"product_id": p, "quantity": "1"}]}
    r = pg.client.post(f"/api/v1/b/{biz}/drafts", json=body, headers=h("alice", **{"Idempotency-Key": uuid.uuid4().hex}))
    assert r.status_code == 201, r.text
    c = r.json()["computation"]
    tax = D(c["igst_total"]) + D(c["cgst_total"]) + D(c["sgst_total"])
    assert (c["taxable_total"], tax) == ("84.75", D("15.26"))  # lines and tax unchanged: 84.75 + 15.26 = 100.01
    assert (c["round_off"], c["doc_total"]) == (round_off, total)  # exact paise on every date (D-111)


def test_the_ca_reads_issued_documents_but_not_drafts(shop):
    """#522: documents.view covers the CA, so the Issued invoices screen it now sees is served, while drafts stay hidden."""
    pg, biz, _ = shop
    listed = pg.client.get(f"/api/v1/b/{biz}/documents", headers=h("cathy"))
    assert listed.status_code == 200
    assert pg.client.get(f"/api/v1/b/{biz}/drafts", headers=h("cathy")).status_code == 404


def test_a_draft_to_an_sez_customer_is_not_ready_until_they_are_a_regular_buyer(shop):  # #868
    pg, biz, _ = shop
    p = make_product(pg, biz, hsn="340120")
    cust = make_customer(pg, biz)
    marked = pg.client.patch(f"/api/v1/b/{biz}/customers/{cust}", json={"buyer_kind": "sez"}, headers=h(**{"If-Match": "1"}))
    assert marked.status_code == 200, marked.text
    d = create(pg, biz, draft_body(p, customer_id=cust)).json()
    assert d["ready"] is False and [b["code"] for b in d["computation"]["blocks"]] == ["buyer_kind_not_supported"]
    cleared = pg.client.patch(f"/api/v1/b/{biz}/customers/{cust}", json={"buyer_kind": "regular"}, headers=h(**{"If-Match": "2"}))
    assert cleared.status_code == 200, cleared.text
    read = pg.client.get(f"/api/v1/b/{biz}/drafts/{d['id']}", headers=h()).json()
    assert read["computation"]["blocks"] == []
