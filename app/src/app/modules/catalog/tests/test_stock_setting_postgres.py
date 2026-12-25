"""The Stock setting (#800): off for every business until it turns it on. While off, nothing writes or shows stock;
turning it on starts afresh, and entries from before stop counting without being changed or removed.

Made-up data. Skipped unless PG_ADMIN_URL points at a disposable server.
"""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.modules.catalog.inventory import receive_confirmed_purchase_line

from .conftest import PG_ADMIN_URL, as_user, new_business, seed_member
from .test_stock_postgres import D, TODAY, line, make_product, movements_in_db, new_item, post, run, shop, stock  # noqa: F401

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")

OPENING = {"quantity": "10", "occurred_on": "2026-11-18"}


def turn(pg, biz, on: bool, sub="alice"):
    version = pg.client.get(f"/api/v1/b/{biz}/profile", headers=as_user(sub)).json()["version"]
    return pg.client.patch(f"/api/v1/b/{biz}/profile", json={"stock_tracking": on},
                           headers={**as_user(sub), "If-Match": str(version)})


@pytest.fixture()
def off(shop):  # noqa: F811
    pg, biz = shop
    assert turn(pg, biz, False).status_code == 200
    return pg, biz


def listed(pg, biz, **params):
    r = pg.client.get(f"/api/v1/b/{biz}/products", params=params, headers=as_user("alice"))
    assert r.status_code == 200, r.text
    return [(i["code"], i["in_stock"]) for i in r.json()["items"]]


def test_a_new_business_has_stock_off_and_turning_it_on_is_audited(pg):
    biz = new_business(pg, "alice")
    got = pg.client.get(f"/api/v1/b/{biz}/profile", headers=as_user("alice")).json()
    assert (got["stock_tracking"], got["stock_since"]) == (False, None)
    r = turn(pg, biz, True)
    assert r.status_code == 200, r.text
    assert r.json()["profile"]["stock_tracking"] is True and r.json()["profile"]["stock_since"] is not None
    assert turn(pg, biz, True).json()["profile"]["stock_since"] == r.json()["profile"]["stock_since"]  # no restart
    with pg.owner.connect() as c:
        data = c.execute(text("select data from platform.audit_log where action = 'business.profile_update'"
                              " and business_id = :b order by at, id"), {"b": biz}).scalars().all()
    assert data == [{"fields": ["stock_tracking"], "stock_tracking": True}]
    seed_member(pg, biz, "bill", "billing")
    assert turn(pg, biz, False, sub="bill").status_code in (403, 404)  # owners and admins only
    stranger = pg.client.patch(f"/api/v1/b/{biz}/profile", json={"stock_tracking": False},
                               headers={**as_user("mallory"), "If-Match": "1"})
    assert stranger.status_code == 404
    assert pg.client.get(f"/api/v1/b/{biz}/profile", headers=as_user("alice")).json()["stock_tracking"] is True


def test_while_off_nothing_shows_and_entries_by_hand_are_refused(off):
    pg, biz = off
    p = make_product(pg, biz)
    base = f"/api/v1/b/{biz}/products/{p['id']}"
    for path, body in ((f"{base}/opening-stock", OPENING),
                       (f"{base}/stock-adjustments", {"quantity": "2", "reason": "Count", "occurred_on": "2026-11-18"})):
        r = post(pg, path, body)
        assert r.status_code == 409 and r.json()["error"]["code"] == "stock_off", r.text
    r = pg.client.get(f"{base}/stock-movements", headers=as_user("alice"))
    assert r.status_code == 409 and r.json()["error"]["code"] == "stock_off"
    line_ = pg.client.get(f"{base}/stock", headers=as_user("alice")).json()
    assert (line_["on_hand"], line_["no_stock"], line_["has_opening"]) == (None, False, False)
    assert stock(pg, biz)["SOAP-1"]["on_hand"] is None
    assert stock(pg, biz, only="no_stock") == {}
    assert listed(pg, biz) == [("SOAP-1", None)]
    assert movements_in_db(pg, biz) == []


def test_while_off_a_purchase_bill_adds_the_product_but_no_stock(off):
    pg, biz = off
    got = run(pg, biz, lambda uow: receive_confirmed_purchase_line(uow, line(new_item=new_item()), today=TODAY))
    assert got.created_product is True and got.movement_id is None
    assert movements_in_db(pg, biz) == []
    assert [code for code, _ in listed(pg, biz)] == ["NEW-1"]


def test_off_then_on_starts_afresh_and_earlier_entries_stop_counting(shop):  # noqa: F811
    pg, biz = shop
    p = make_product(pg, biz)
    base = f"/api/v1/b/{biz}/products/{p['id']}"
    assert post(pg, f"{base}/opening-stock", OPENING).status_code == 201
    adj = post(pg, f"{base}/stock-adjustments", {"quantity": "-3", "reason": "Damaged", "occurred_on": "2026-11-18"})
    assert listed(pg, biz) == [("SOAP-1", "7.000")]
    assert turn(pg, biz, False).status_code == 200
    assert turn(pg, biz, True).status_code == 200
    # Nothing was changed or removed, but none of it counts or shows now.
    assert movements_in_db(pg, biz) == [("opening", D("10.000")), ("adjustment", D("-3.000"))]
    assert listed(pg, biz) == [("SOAP-1", "0.000")]
    assert pg.client.get(f"{base}/stock-movements", headers=as_user("alice")).json()["items"] == []
    undo = post(pg, f"/api/v1/b/{biz}/stock-movements/{adj.json()['id']}/reversals", {"reason": "Mistake"})
    assert undo.status_code == 409 and undo.json()["error"]["code"] == "before_stock_on"
    # Opening stock can be entered again, once.
    assert pg.client.get(f"{base}/stock", headers=as_user("alice")).json()["has_opening"] is False
    again = post(pg, f"{base}/opening-stock", {**OPENING, "quantity": "4", "unit_cost": "12.50"})
    assert again.status_code == 201, again.text
    # The table keeps one opening row per product ever (#797), so this period's opening is a marked adjustment.
    assert (again.json()["kind"], again.json()["reason"]) == ("adjustment", "Opening stock (stock turned on again)")
    assert again.json()["is_opening"] is True
    assert pg.client.get(f"{base}/stock", headers=as_user("alice")).json()["has_opening"] is True
    undo = post(pg, f"/api/v1/b/{biz}/stock-movements/{again.json()['id']}/reversals", {"reason": "Mistake"})
    assert undo.status_code == 409 and undo.json()["error"]["code"] == "cannot_reverse_opening"
    second = post(pg, f"{base}/opening-stock", OPENING)
    assert second.status_code == 409 and second.json()["error"]["code"] == "opening_exists"
    assert listed(pg, biz) == [("SOAP-1", "4.000")]


def test_the_products_list_sorts_by_what_is_in_stock(shop):  # noqa: F811
    pg, biz = shop
    for code, qty in (("A-1", "5"), ("B-1", None), ("C-1", "12.5")):
        p = make_product(pg, biz, code=code)
        if qty:
            assert post(pg, f"/api/v1/b/{biz}/products/{p['id']}/opening-stock", {**OPENING, "quantity": qty}).status_code == 201
    assert listed(pg, biz, sort="in_stock") == [("B-1", "0.000"), ("A-1", "5.000"), ("C-1", "12.500")]
    assert listed(pg, biz, sort="-in_stock") == [("C-1", "12.500"), ("A-1", "5.000"), ("B-1", "0.000")]
    other = new_business(pg, "mallory")
    r = pg.client.get(f"/api/v1/b/{other}/products", params={"sort": "in_stock"}, headers=as_user("mallory"))
    assert r.json()["items"] == []  # another business's products and stock stay out of sight


def test_the_products_list_has_a_price_needed_view(shop):  # noqa: F811
    pg, biz = shop
    make_product(pg, biz)
    run(pg, biz, lambda uow: receive_confirmed_purchase_line(uow, line(new_item=new_item()), today=TODAY))
    r = pg.client.get(f"/api/v1/b/{biz}/products", params={"filter": "price_needed"}, headers=as_user("alice")).json()
    assert [i["code"] for i in r["items"]] == ["NEW-1"] and r["counts"]["price_needed"] == 1 and r["rows"] == 1


def test_two_tries_at_opening_stock_at_once_leave_one(shop):  # noqa: F811
    pg, biz = shop
    p = make_product(pg, biz)
    first = post(pg, f"/api/v1/b/{biz}/products/{p['id']}/opening-stock", OPENING, key=uuid.uuid4().hex)
    again = post(pg, f"/api/v1/b/{biz}/products/{p['id']}/opening-stock", OPENING, key=uuid.uuid4().hex)
    assert (first.status_code, again.status_code) == (201, 409)
    assert [k for k, _ in movements_in_db(pg, biz)] == ["opening"]


def test_the_table_keeps_one_opening_per_product_each_time_stock_is_turned_on(shop):  # noqa: F811
    pg, biz = shop
    p = make_product(pg, biz)
    assert post(pg, f"/api/v1/b/{biz}/products/{p['id']}/opening-stock", OPENING).status_code == 201
    with pytest.raises(DBAPIError), pg.owner.begin() as c:  # a second opening row in the same period
        c.execute(text("insert into catalog.stock_movements (id, business_id, product_id, kind, quantity, occurred_on,"
                       " reason, opening_period, created_by) select gen_random_uuid(), business_id, product_id,"
                       " 'adjustment', 1, occurred_on, :r, opening_period, created_by from catalog.stock_movements"
                       " where business_id = :b"), {"b": biz, "r": "Opening stock (stock turned on again)"})


def test_a_hand_entry_with_the_reopening_words_is_only_an_adjustment(shop):  # noqa: F811
    """Only set_opening marks opening stock (opening_period); the words of a reason can't."""
    pg, biz = shop
    p = make_product(pg, biz)
    base = f"/api/v1/b/{biz}/products/{p['id']}"
    fake = post(pg, f"{base}/stock-adjustments", {"quantity": "3", "reason": "Opening stock (stock turned on again)",
                                                   "occurred_on": "2026-11-18"})
    assert fake.status_code == 201 and fake.json()["is_opening"] is False
    assert pg.client.get(f"{base}/stock", headers=as_user("alice")).json()["has_opening"] is False
    assert post(pg, f"{base}/opening-stock", OPENING).status_code == 201  # the real opening is still allowed
    assert post(pg, f"/api/v1/b/{biz}/stock-movements/{fake.json()['id']}/reversals", {"reason": "Mistake"}).status_code == 201
