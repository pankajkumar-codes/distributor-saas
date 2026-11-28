"""Purchase invoices in two sections (#546, D-129), on PostgreSQL as app_rw: goods the business will sell (lines become
products and stock, an existing product is matched by name) and setup and business use (recorded only, no product, no
stock). Skipped unless PG_ADMIN_URL is set. Synthetic PDFs only."""

import uuid

import pytest
from sqlalchemy import text

from .conftest import PG_ADMIN_URL, new_business, scalar
from .test_purchases_postgres import SUPPLIER, confirm_body, invoice, line, shop  # noqa: F401  (shop is a fixture)
from .test_uploads_postgres import get, post, run_jobs
from .test_uploads_postgres import shop as plain_shop  # noqa: F401  (a fixture shop needs)

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")


def read_as(shop_, name, content, purpose, sub="alice"):
    pg, biz, _ = shop_
    started = post(pg, f"/api/v1/b/{biz}/purchase-files",
                   {"file_name": name, "size_bytes": len(content), "purpose": purpose}, sub=sub, key=uuid.uuid4().hex)
    assert started.status_code == 201, started.text
    up = started.json()["upload"]
    assert pg.client.post(up["url"], data=up["fields"], files={"file": (name, content, "application/pdf")}).status_code == 204
    file_id = started.json()["file_id"]
    assert post(pg, f"/api/v1/b/{biz}/purchase-files/{file_id}/complete", sub=sub).status_code == 202
    run_jobs(shop_)
    return get(pg, f"/api/v1/b/{biz}/purchase-drafts?file_id={file_id}", sub).json()["drafts"]


def use_line(draft_line=None, **kw):
    return {"draft_line_id": draft_line, "product_name": "Laptop, 14 inch", "taxable_value": "200.00", "gst_rate": "18",
            "cgst": "18.00", "sgst": "18.00", **kw}


def movements(pg):
    return scalar(pg.owner, "select count(*) from catalog.stock_movements")


def products(pg):
    return scalar(pg.owner, "select count(*) from catalog.products")


def test_each_section_lists_its_own_files_and_bills_to_check(shop):  # noqa: F811
    pg, biz, _ = shop
    (g,) = read_as(shop, "goods.pdf", invoice("G-1"), "resale")
    (s,) = read_as(shop, "laptop.pdf", invoice("S-1"), "business_use")
    assert (g["purpose"], s["purpose"]) == ("resale", "business_use")
    base = f"/api/v1/b/{biz}"
    for purpose, mine in (("resale", g), ("business_use", s)):
        drafts = get(pg, f"{base}/purchase-drafts?open_only=true&purpose={purpose}").json()["drafts"]
        assert [d["id"] for d in drafts] == [mine["id"]]
        files = get(pg, f"{base}/purchase-files?purpose={purpose}").json()["files"]
        assert [f["purpose"] for f in files] == [purpose]
    assert len(get(pg, f"{base}/purchase-drafts?open_only=true").json()["drafts"]) == 2
    assert get(pg, f"{base}/purchase-drafts?purpose=stock").status_code == 422
    assert post(pg, f"{base}/purchase-files", {"file_name": "x.pdf", "size_bytes": 10, "purpose": "assets"},
                key=uuid.uuid4().hex).status_code == 422


def test_a_business_use_bill_adds_no_product_and_no_stock(shop):  # noqa: F811
    pg, biz, _ = shop
    (d,) = read_as(shop, "laptop.pdf", invoice("S-1"), "business_use")
    body = confirm_body(d, doc_number="S-1", purpose="business_use", invoice_total="472.00",
                        lines=[use_line(d["lines"][0]["id"], hsn="8471", quantity="1"),
                               use_line(d["lines"][1]["id"], product_name="Setup and installation")])
    done = post(pg, f"/api/v1/b/{biz}/purchase-drafts/{d['id']}/confirm", body)
    assert done.status_code == 201, done.text
    out = done.json()
    assert (out["purpose"], out["reverse_charge"], out["received"], out["tax_total"]) == ("business_use", False, [], "72.00")
    assert (products(pg), movements(pg)) == (0, 0)
    got = pg.owner.connect().execute(text(
        "select product_name, hsn, quantity, product_id, created_product, purpose from imports.purchase_review_lines"
        " order by line_no")).all()
    assert [tuple(r) for r in got] == [("Laptop, 14 inch", "8471", 1, None, False, "business_use"),
                                       ("Setup and installation", None, None, None, False, "business_use")]
    listed = get(pg, f"/api/v1/b/{biz}/purchase-invoices?purpose=business_use").json()["invoices"]
    assert [(i["doc_number"], i["tax_total"]) for i in listed] == [("S-1", "72.00")]
    assert get(pg, f"/api/v1/b/{biz}/purchase-invoices?purpose=resale").json()["invoices"] == []


def test_a_business_use_line_cannot_name_a_product_and_a_goods_line_still_must(shop):  # noqa: F811
    pg, biz, _ = shop
    (d,) = read_as(shop, "laptop.pdf", invoice("S-1"), "business_use")
    url = f"/api/v1/b/{biz}/purchase-drafts/{d['id']}/confirm"
    r = post(pg, url, confirm_body(d, purpose="business_use", lines=[line(d["lines"][0]["id"])]))
    assert (r.status_code, r.json()["error"]["code"], r.json()["error"]["field"]) == (
        422, "business_use_has_no_product", "lines.0.product_id")
    r = post(pg, url, confirm_body(d, purpose="business_use", lines=[use_line(hsn="12")]))
    assert (r.status_code, r.json()["error"]["code"]) == (422, "hsn_invalid")
    r = post(pg, url, confirm_body(d, purpose="business_use", lines=[use_line(quantity="0")]))
    assert (r.status_code, r.json()["error"]["code"]) == (422, "quantity_invalid")
    r = post(pg, url, confirm_body(d, purpose="business_use", lines=[use_line(product_name=" ")]))
    assert (r.status_code, r.json()["error"]["code"]) == (422, "product_name_invalid")
    r = post(pg, url, confirm_body(d, purpose="resale", lines=[use_line(hsn="8471", quantity="1")]))
    assert (r.status_code, r.json()["error"]["code"]) == (422, "product_or_new_item")
    r = post(pg, url, confirm_body(d, purpose="resale", lines=[line(d["lines"][0]["id"], hsn=None)]))
    assert (r.status_code, r.json()["error"]["code"]) == (422, "hsn_invalid")
    assert scalar(pg.owner, "select count(*) from imports.purchase_reviews") == 0


def test_a_bill_can_be_moved_to_the_other_section_when_it_is_confirmed(shop):  # noqa: F811
    pg, biz, _ = shop
    (d,) = read_as(shop, "goods.pdf", invoice("G-1"), "resale")  # uploaded under goods, but it is a laptop
    done = post(pg, f"/api/v1/b/{biz}/purchase-drafts/{d['id']}/confirm",
                confirm_body(d, purpose="business_use", reverse_charge=True, lines=[use_line()]))
    assert done.status_code == 201, done.text
    row = pg.owner.connect().execute(text("select purpose, reverse_charge from imports.purchase_reviews")).one()
    assert tuple(row) == ("business_use", True)
    assert movements(pg) == 0


def test_the_database_refuses_a_business_use_line_with_a_product_or_a_goods_line_without_one(shop):  # noqa: F811
    pg, biz, _ = shop
    (d,) = read_as(shop, "goods.pdf", invoice("G-1"), "resale")
    assert post(pg, f"/api/v1/b/{biz}/purchase-drafts/{d['id']}/confirm", confirm_body(d)).status_code == 201
    review = scalar(pg.owner, "select id from imports.purchase_reviews")
    for purpose, product in (("business_use", str(uuid.uuid4())), ("resale", None)):
        with pytest.raises(Exception, match="purchase_review_lines_purpose_shape"):
            with pg.owner.begin() as c:
                c.execute(text(
                    "insert into imports.purchase_review_lines (id, business_id, review_id, line_no, product_id,"
                    " created_product, product_name, hsn, quantity, taxable_value, gst_rate, purpose)"
                    " values (:i, :b, :r, 9, :p, false, 'X', '8471', 1, 1, 18, :pu)"),
                    {"i": uuid.uuid4(), "b": biz, "r": review, "p": product, "pu": purpose})


def test_a_goods_line_named_like_one_product_is_matched_and_a_shared_name_is_not(shop):  # noqa: F811
    pg, biz, _ = shop
    base = f"/api/v1/b/{biz}"
    (first,) = read_as(shop, "one.pdf", invoice("G-1", descriptions=("Cotton  TEE", "Wool cap")), "resale")
    assert [ln["match"] for ln in first["lines"]] == [None, None]  # nothing in the catalog yet
    lines = [line(first["lines"][0]["id"], product_name="Cotton tee"),
             line(first["lines"][1]["id"], "CAP-1", product_name="Wool cap", hsn="6110", quantity="1",
                  taxable_value="100.00", cgst="9.00", sgst="9.00")]
    assert post(pg, f"{base}/purchase-drafts/{first['id']}/confirm", confirm_body(first, lines=lines)).status_code == 201
    tee = scalar(pg.owner, "select id from catalog.products where code = 'TEE-1'")
    with pg.owner.begin() as c:  # a second product with the cap's name: that name is no longer one product's
        c.execute(text("insert into catalog.products (id, business_id, code, name, uqc, sale_rate, tax_category, created_by,"
                       " updated_by)"
                       " select :i, business_id, 'CAP-2', 'wool cap', 'NOS', 0, 'taxable', created_by, created_by"
                       " from catalog.products"
                       " where code = 'CAP-1'"), {"i": uuid.uuid4()})
    (second,) = read_as(shop, "two.pdf", invoice("G-2", descriptions=("cotton tee", "Wool Cap")), "resale")
    m = [ln["match"] for ln in second["lines"]]
    assert m[0] == {"product_id": str(tee), "code": "TEE-1", "name": "Cotton tee"}
    assert m[1] is None
    (third,) = read_as(shop, "three.pdf", invoice("S-3", descriptions=("Cotton tee", "Wool cap")), "business_use")
    assert [ln["match"] for ln in third["lines"]] == [None, None]  # no matching for business use
    other = new_business(pg, "bob")  # another business's products are never offered
    assert get(pg, f"/api/v1/b/{other}/purchase-drafts/{second['id']}", sub="bob").status_code == 404


def test_the_audit_row_names_the_section_and_no_values(shop):  # noqa: F811
    pg, biz, _ = shop
    (d,) = read_as(shop, "laptop.pdf", invoice("S-1"), "business_use")
    post(pg, f"/api/v1/b/{biz}/purchase-drafts/{d['id']}/confirm",
         confirm_body(d, purpose="business_use", lines=[use_line()]))
    data = pg.owner.connect().execute(text(
        "select data from platform.audit_log where action = 'imports.purchase_confirmed'")).scalar_one()
    assert set(data) == {"review_id", "draft_id", "lines", "purpose", "reverse_charge"}
    assert (data["purpose"], data["reverse_charge"]) == ("business_use", False)
    assert SUPPLIER not in str(data)


def test_the_goods_received_date_is_kept_checked_and_listed(shop):  # noqa: F811
    pg, biz, _ = shop
    (d,) = read_as(shop, "laptop.pdf", invoice("S-1"), "business_use")
    url = f"/api/v1/b/{biz}/purchase-drafts/{d['id']}/confirm"
    base = confirm_body(d, purpose="business_use", lines=[use_line()])
    r = post(pg, url, {**base, "received_on": "2000-01-01"})
    assert (r.status_code, r.json()["error"]["code"], r.json()["error"]["field"]) == (
        422, "received_on_before_bill", "received_on")
    r = post(pg, url, {**base, "received_on": "2999-01-01"})
    assert (r.status_code, r.json()["error"]["code"]) == (422, "received_on_in_future")
    r = post(pg, url, {**base, "received_on": base["doc_date"]})  # the bill date itself is no date at all
    assert (r.status_code, r.json()["received_on"]) == (201, None)
    (e,) = read_as(shop, "chair.pdf", invoice("S-2"), "business_use")
    late = post(pg, f"/api/v1/b/{biz}/purchase-drafts/{e['id']}/confirm",
                {**confirm_body(e, doc_number="S-2", purpose="business_use", lines=[use_line()]),
                 "doc_date": "2026-01-10", "received_on": "2026-02-03"})
    assert (late.status_code, late.json()["received_on"]) == (201, "2026-02-03"), late.text
    listed = get(pg, f"/api/v1/b/{biz}/purchase-invoices?purpose=business_use").json()["invoices"]
    assert sorted((i["doc_number"], i["received_on"]) for i in listed) == [("S-2", "2026-02-03"), ("SUP-1", None)]
    (f,) = read_as(shop, "desk.pdf", invoice("S-3"), "business_use")
    with pytest.raises(Exception, match="purchase_reviews_received_after_bill"):  # the database holds the rule too
        with pg.owner.begin() as c:
            c.execute(text(
                "insert into imports.purchase_reviews (id, business_id, draft_id, decision, supplier_gstin, doc_number,"
                " doc_key, fy, doc_date, created_by, purpose, received_on) values (:i, :b, :d, 'confirmed', :g, 'S-3',"
                " 'S-3', '2025-26', '2026-01-10', :u, 'business_use', '2026-01-09')"),
                {"i": uuid.uuid4(), "b": biz, "d": f["id"], "g": SUPPLIER, "u": uuid.uuid4()})
