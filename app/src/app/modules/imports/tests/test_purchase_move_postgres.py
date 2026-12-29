"""Moving bills not confirmed yet between the two purchase sections (#954, D-224), on PostgreSQL as app_rw. Skipped
unless PG_ADMIN_URL is set. Synthetic PDFs only."""

import pytest
from sqlalchemy import text

from .conftest import PG_ADMIN_URL, new_business
from .test_purchase_sections_postgres import products, read_as, use_line
from .test_purchases_postgres import confirm_body, invoice, shop  # noqa: F401  (shop is a fixture)
from .test_uploads_postgres import get, post
from .test_uploads_postgres import shop as plain_shop  # noqa: F401  (a fixture shop needs)

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")


def move(pg, biz, ids, purpose, sub="alice"):
    return post(pg, f"/api/v1/b/{biz}/purchase-files/move", {"file_ids": ids, "purpose": purpose}, sub=sub)


def open_ids(pg, biz, purpose):
    return {d["file_id"] for d in get(pg, f"/api/v1/b/{biz}/purchase-drafts?open_only=true&purpose={purpose}").json()["drafts"]}


def test_several_bills_move_to_goods_and_back_and_a_moved_bill_adds_its_products(shop):  # noqa: F811
    pg, biz, _ = shop
    (a,) = read_as(shop, "molecule-1.pdf", invoice("M-1"), "business_use")
    (b,) = read_as(shop, "molecule-2.pdf", invoice("M-2"), "business_use")
    out = move(pg, biz, [a["file_id"], b["file_id"]], "resale")
    assert out.status_code == 200, out.text
    assert {f["purpose"] for f in out.json()["files"]} == {"resale"}
    assert open_ids(pg, biz, "resale") == {a["file_id"], b["file_id"]} and open_ids(pg, biz, "business_use") == set()
    d = get(pg, f"/api/v1/b/{biz}/purchase-drafts/{a['id']}").json()
    assert d["purpose"] == "resale" and d["lines"] == a["lines"]  # the bill's lines are as read, under the new section
    # Moving to the section it is already in changes nothing and is no error.
    assert move(pg, biz, [a["file_id"]], "resale").status_code == 200
    events = pg.owner.connect().execute(
        text("select count(*) from platform.audit_log where action = 'imports.purchase_file_moved'")).scalar()
    assert events == 2
    # One goes back; the other is confirmed as goods and adds its products as usual.
    assert move(pg, biz, [b["file_id"]], "business_use").status_code == 200
    before = products(pg)
    done = post(pg, f"/api/v1/b/{biz}/purchase-drafts/{a['id']}/confirm", confirm_body(d, doc_number="M-1"))
    assert done.status_code == 201, done.text
    assert done.json()["purpose"] == "resale" and products(pg) > before


def test_a_confirmed_bill_is_not_moved_and_then_nothing_moves(shop):  # noqa: F811
    pg, biz, _ = shop
    (a,) = read_as(shop, "laptop.pdf", invoice("S-1"), "business_use")
    (b,) = read_as(shop, "goods.pdf", invoice("G-1"), "business_use")
    body = confirm_body(a, doc_number="S-1", purpose="business_use", invoice_total="472.00",
                        lines=[use_line(a["lines"][0]["id"], hsn="8471", quantity="1"),
                               use_line(a["lines"][1]["id"], product_name="Setup and installation")])
    assert post(pg, f"/api/v1/b/{biz}/purchase-drafts/{a['id']}/confirm", body).status_code == 201
    out = move(pg, biz, [a["file_id"], b["file_id"]], "resale")
    assert out.status_code == 409
    err = out.json()["error"]
    assert err["code"] == "purchase_file_confirmed" and "laptop.pdf" in err["message"] and "Nothing was moved" in err["message"]
    assert open_ids(pg, biz, "business_use") == {b["file_id"]}  # all or none: the other one did not move either
    # A bill set aside is not confirmed: it may move.
    assert post(pg, f"/api/v1/b/{biz}/purchase-drafts/{b['id']}/discard").status_code == 200
    assert move(pg, biz, [b["file_id"]], "resale").status_code == 200


def test_another_businesss_bill_a_bad_section_and_a_member_who_cant_upload_are_refused(shop):  # noqa: F811
    pg, biz, _ = shop
    (a,) = read_as(shop, "goods.pdf", invoice("G-1"), "business_use")
    other = new_business(pg, "mallory")
    assert move(pg, other, [a["file_id"]], "resale", sub="mallory").status_code == 404
    assert move(pg, biz, [a["file_id"], "01a2bb98-9b0e-7e9a-9ca0-113ea906daf7"], "resale").status_code == 404
    assert move(pg, biz, [a["file_id"]], "stock").status_code == 422
    assert move(pg, biz, [], "resale").status_code == 422
    assert move(pg, biz, [a["file_id"]], "resale", sub="cathy").status_code == 404  # the CA may look, not move (refusals look like not found)
    assert open_ids(pg, biz, "business_use") == {a["file_id"]}
