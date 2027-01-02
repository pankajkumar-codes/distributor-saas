"""A company on each product, the company filter and "Set company" for many, and the stock file (Excel and PDF) a
business downloads for a company's super stockist (#989, D-232). Made-up data. Skipped unless PG_ADMIN_URL is set.
The clock is frozen at 2026-10-27 18:30 India time."""

import json
import uuid
from datetime import datetime
from io import BytesIO

import pytest
from openpyxl import load_workbook
from sqlalchemy import text

from app import api as app_api
from platform_common import jobs, render
from platform_common.clock import IST, FrozenClock, get_clock
from platform_common.queue import FakeQueue, set_queue
from platform_common.storage import LocalObjectStore, set_store

from ..stock_file import MAX_ROWS, Filters, file_name, quantity
from .conftest import PG_ADMIN_URL, as_user, new_business, seed_member, stock_on
from .test_products_postgres import make, post, url

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")
NOW = datetime(2026, 10, 27, 18, 30, tzinfo=IST)


@pytest.fixture()
def shop(pg, tmp_path):
    app_api.app.dependency_overrides[get_clock] = lambda: FrozenClock(NOW)
    jobs_q, render_q, store = FakeQueue(), FakeQueue(), LocalObjectStore(tmp_path)
    set_queue(jobs_q)
    render.set_render_queue(render_q)
    set_store(store)
    biz = new_business(pg, "alice")
    other = new_business(pg, "bob")
    try:
        yield pg, biz, other, jobs_q, render_q, store, tmp_path
    finally:
        set_queue(None)
        render.set_render_queue(None)
        set_store(None)


def get(pg, path, sub="alice", **params):
    return pg.client.get(path, params=params, headers=as_user(sub))


def listed(pg, biz, sub="alice", **params):
    r = get(pg, url(biz), sub, **params)
    assert r.status_code == 200, r.text
    return r.json()


def opening(pg, biz, pid, qty):
    r = post(pg, f"/api/v1/b/{biz}/products/{pid}/opening-stock", {"quantity": qty, "occurred_on": "2026-10-01"})
    assert r.status_code == 201, r.text


def set_company(pg, biz, ids, company, sub="alice"):
    return post(pg, f"/api/v1/b/{biz}/products/set-company", {"product_ids": ids, "company": company}, sub=sub)


def workbook(tmp_path, biz):
    files = [p for p in tmp_path.rglob("*") if p.is_file() and p.read_bytes()[:2] == b"PK" and str(biz) in str(p)]
    assert len(files) == 1
    return load_workbook(BytesIO(files[0].read_bytes())).active


# --- Company on a product ------------------------------------------------------------------------------------------


def test_a_product_keeps_its_company_and_the_list_filters_and_sorts_by_it(shop):
    pg, biz, *_ = shop
    a = make(pg, biz, code="MOL-1", company="  Molecule  ")
    make(pg, biz, code="NAT-1", company="Nature Essence")
    make(pg, biz, code="MOL-2", company="molecule")
    make(pg, biz, code="TOY-1")
    assert a["company"] == "Molecule"  # the ends trimmed, inner text as typed
    mol = listed(pg, biz, company="MOLECULE")
    assert [p["code"] for p in mol["items"]] == ["MOL-1", "MOL-2"] and mol["rows"] == 2
    assert [p["code"] for p in listed(pg, biz, company="-")["items"]] == ["TOY-1"]
    assert [p["code"] for p in listed(pg, biz, sort="company")["items"]][:3] == ["MOL-1", "MOL-2", "NAT-1"]
    companies = get(pg, f"/api/v1/b/{biz}/product-companies").json()
    # one company whatever the case, shown as one of its spellings
    assert [(c["name"].lower(), c["products"]) for c in companies] == [("molecule", 2), ("nature essence", 1)]


def test_a_company_is_edited_cleared_and_checked(shop):
    pg, biz, *_ = shop
    p = make(pg, biz, code="MOL-1", company="Molecule")
    r = pg.client.patch(url(biz, f"/{p['id']}"), json={"company": ""}, headers={**as_user("alice"), "If-Match": str(p["version"])})
    assert r.status_code == 200 and r.json()["company"] is None
    r = pg.client.patch(url(biz, f"/{p['id']}"), json={"company": "x" * 101},
                        headers={**as_user("alice"), "If-Match": str(r.json()["version"])})
    assert (r.status_code, r.json()["error"]["code"], r.json()["error"]["field"]) == (422, "company_invalid", "company")
    r = post(pg, url(biz), {**_body("BAD-1"), "company": "Mol\tecule"})
    assert r.json()["error"]["code"] == "text_invalid"
    # "-" is the filter's "No company", so no company may be called that
    r = post(pg, url(biz), {**_body("BAD-2"), "company": " - "})
    assert (r.status_code, r.json()["error"]["code"]) == (422, "company_invalid")
    assert set_company(pg, biz, [p["id"]], "-").status_code == 422


def _body(code):
    return {"code": code, "name": "Neem soap 100 g", "hsn": "3401", "uqc": "PCS", "sale_rate": "45.50", "mrp": "53.69",
            "tax_category": "taxable", "rate": {"rate": "18", "valid_from": "2026-04-01"}}


def test_set_company_changes_the_ticked_products_all_or_none_and_is_audited(shop):
    pg, biz, other, *_ = shop
    ids = [make(pg, biz, code=f"P-{n}")["id"] for n in range(3)]
    r = set_company(pg, biz, ids[:2], "Molecule")
    assert (r.status_code, r.json()) == (200, {"changed": 2})
    assert set_company(pg, biz, ids, "Molecule").json() == {"changed": 1}  # the first two had it already
    theirs = make(pg, other, sub="bob", code="B-1")["id"]
    r = set_company(pg, biz, [ids[0], theirs], "Nature Essence")  # another business's product: 404, nothing changes
    assert r.status_code == 404
    assert {p["company"] for p in listed(pg, biz)["items"]} == {"Molecule"}
    assert listed(pg, other, sub="bob")["items"][0]["company"] is None
    assert set_company(pg, biz, ids, None).json() == {"changed": 3}
    r = set_company(pg, biz, [str(uuid.uuid4()) for _ in range(201)], "X")
    assert r.status_code == 422  # at most 200 at once
    with pg.owner.connect() as c:
        rows = c.execute(text("select data from platform.audit_log where business_id = :b and action = 'product.updated'"),
                         {"b": biz}).scalars().all()
    assert len(rows) == 6 and all(d["fields"] == ["company"] for d in rows)


def test_a_company_already_used_is_suggested_for_products_whose_name_holds_it(shop):
    pg, biz, other, *_ = shop
    make(pg, biz, code="MOL-1", name="Molecule shampoo", company="Molecule")
    make(pg, biz, code="NAT-1", name="Nature Essence face wash", company="Nature Essence")
    hit = make(pg, biz, code="MOL-2", name="MOLECULE hair oil 100 ml")["id"]
    make(pg, biz, code="MOL-3", name="Molecules kit")  # not the whole word
    make(pg, biz, code="TWO-1", name="Molecule and Nature Essence gift box")  # two companies: not guessed
    make(pg, biz, code="TOY-1", name="Toy car")
    make(pg, other, sub="bob", code="B-1", name="Molecule soap")  # another business's product is never listed
    r = get(pg, f"/api/v1/b/{biz}/company-suggestions")
    assert r.status_code == 200
    assert [(s["code"], s["company"]) for s in r.json()] == [("MOL-2", "Molecule")]
    assert [p["company"] for p in listed(pg, biz, q="MOL-2")["items"]] == [None]  # only suggested, never set
    assert set_company(pg, biz, [hit], "Molecule").json() == {"changed": 1}
    assert get(pg, f"/api/v1/b/{biz}/company-suggestions").json() == []
    assert get(pg, f"/api/v1/b/{other}/company-suggestions", sub="bob").json() == []  # bob uses no company yet
    assert get(pg, f"/api/v1/b/{biz}/company-suggestions", sub="bob").status_code == 404


def test_a_member_who_cant_edit_products_cant_set_a_company(shop):
    pg, biz, *_ = shop
    seed_member(pg, biz, "cathy", "ca")
    pid = make(pg, biz, code="P-1")["id"]
    assert set_company(pg, biz, [pid], "Molecule", sub="cathy").status_code in (403, 404)


# --- The stock file ------------------------------------------------------------------------------------------------


def test_while_stock_is_off_there_is_no_file(shop):
    pg, biz, *_ = shop
    make(pg, biz, code="P-1")
    for path in ("excel", "pdf"):
        r = post(pg, f"/api/v1/b/{biz}/stock-file/{path}", {})
        assert (r.status_code, r.json()["error"]["code"]) == (409, "stock_off")
        assert "Turn on Stock" in r.json()["error"]["fix"]


def test_the_excel_file_lists_one_company_with_the_header_and_no_prices(shop):
    pg, biz, other, _, _, _, tmp_path = shop
    stock_on(pg, biz)
    a = make(pg, biz, code="MOL-1", name="Hair oil 100 ml", company="Molecule")
    b = make(pg, biz, code="MOL-2", name="=HYPERLINK(\"x\")", company="Molecule")
    make(pg, biz, code="NAT-1", company="Nature Essence")
    opening(pg, biz, a["id"], "12")
    opening(pg, biz, b["id"], "2.5")
    r = post(pg, f"/api/v1/b/{biz}/stock-file/excel", {"company": "molecule"})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Stock molecule 2026-10-27 18-30.xlsx" and r.json()["url"]
    ws = workbook(tmp_path, biz)
    cells = [[c.value for c in row] for row in ws.iter_rows()]
    text_ = [v for row in cells for v in row if isinstance(v, str)]
    assert "Stock statement" in text_ and any(v.startswith("Made on 27 Oct 2026, 06:30 PM IST. Company: molecule") for v in text_)
    assert any("Amazon, Flipkart and Meesho" in v for v in text_)
    head = next(i for i, row in enumerate(cells) if row[0] == "Code")
    assert cells[head] == ["Code", "Product", "Company", "HSN", "Unit", "MRP (₹)", "In stock"]
    body = cells[head + 1:]
    assert [(r[0], r[1], r[2], r[4], float(r[6])) for r in body] == [
        ("MOL-1", "Hair oil 100 ml", "Molecule", "PCS", 12.0), ("MOL-2", "=HYPERLINK(\"x\")", "Molecule", "PCS", 2.5)]
    assert all(c.data_type != "f" for row in ws.iter_rows() for c in row)  # the formula-looking name stays text
    assert not any("45.50" in str(v) for v in text_)  # no selling rate
    assert post(pg, f"/api/v1/b/{other}/stock-file/excel", {}, sub="alice").status_code == 404  # another business's


def test_products_at_zero_stock_are_listed_and_a_too_long_list_is_refused(shop, monkeypatch):
    pg, biz, _, _, _, _, tmp_path = shop
    stock_on(pg, biz)
    make(pg, biz, code="P-1")
    make(pg, biz, code="P-2")
    assert post(pg, f"/api/v1/b/{biz}/stock-file/excel", {}).status_code == 200
    ws = workbook(tmp_path, biz)
    codes = [row[0].value for row in ws.iter_rows() if row[0].value in ("P-1", "P-2")]
    assert codes == ["P-1", "P-2"]
    from .. import stock_file
    monkeypatch.setattr(stock_file, "MAX_ROWS", 1)
    r = post(pg, f"/api/v1/b/{biz}/stock-file/excel", {})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "stock_file_too_big")


def test_the_pdf_is_made_by_the_renderer_from_the_same_rows(shop):
    pg, biz, other, jobs_q, render_q, store, _ = shop
    stock_on(pg, biz)
    a = make(pg, biz, code="MOL-1", company="Molecule")
    opening(pg, biz, a["id"], "12")
    r = post(pg, f"/api/v1/b/{biz}/stock-file/pdf", {"company": "Molecule"})
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    status = f"/api/v1/b/{biz}/stock-file/pdf/{job_id}"
    assert get(pg, status).json()["status"] == "queued"
    jobs_q.drain(jobs.handle_message)
    assert get(pg, status).json()["status"] == "rendering"
    body = json.loads(store.get_bytes(biz, f"render-input/b/{biz}/{job_id}/input.json"))
    assert body["template"] == "stock-statement" and body["subtitle"][1] == "Company: Molecule"
    assert body["rows"] == [["MOL-1", "Neem soap 100 g", "Molecule", "3401", "PCS", "53.69", "12"]]
    assert body["seller"]["name"] and "logo" not in body
    store.put(biz, render.document_key(biz, uuid.UUID(job_id)), b"%PDF-1.7 test", "application/pdf")
    ready = get(pg, status).json()
    assert ready["status"] == "ready" and ready["url"]
    assert get(pg, f"/api/v1/b/{other}/stock-file/pdf/{job_id}", sub="bob").status_code == 404  # another business's
    assert get(pg, f"/api/v1/b/{biz}/stock-file/pdf/{uuid.uuid4()}").status_code == 404


def test_the_ticked_products_alone_make_the_file_excel_and_pdf(shop):
    pg, biz, other, jobs_q, _, store, tmp_path = shop
    stock_on(pg, biz)
    a = make(pg, biz, code="MOL-1", company="Molecule")["id"]
    make(pg, biz, code="MOL-2", company="Molecule")
    c = make(pg, biz, code="NAT-1", company="Nature Essence")["id"]
    opening(pg, biz, a, "3")
    # the ticks win over the company picked on the list
    r = post(pg, f"/api/v1/b/{biz}/stock-file/excel", {"company": "Molecule", "product_ids": [c, a, a]})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Stock 2026-10-27 18-30.xlsx"
    cells = [[x.value for x in row] for row in workbook(tmp_path, biz).iter_rows()]
    head = next(i for i, row in enumerate(cells) if row[0] == "Code")
    assert [row[0] for row in cells[head + 1:]] == ["MOL-1", "NAT-1"]
    assert any(isinstance(v, str) and v.endswith("2 ticked products.") for row in cells for v in row)
    theirs = make(pg, other, sub="bob", code="B-1")["id"]
    assert post(pg, f"/api/v1/b/{biz}/stock-file/excel", {"product_ids": [a, theirs]}).status_code == 404
    assert post(pg, f"/api/v1/b/{biz}/stock-file/excel", {"product_ids": [str(uuid.uuid4()) for _ in range(101)]}).status_code == 422
    r = post(pg, f"/api/v1/b/{biz}/stock-file/pdf", {"product_ids": [c]})
    assert r.status_code == 202, r.text
    jobs_q.drain(jobs.handle_message)
    body = json.loads(store.get_bytes(biz, f"render-input/b/{biz}/{r.json()['job_id']}/input.json"))
    assert body["subtitle"][1] == "1 ticked product" and [row[0] for row in body["rows"]] == ["NAT-1"]
    assert post(pg, f"/api/v1/b/{biz}/stock-file/pdf", {"product_ids": [theirs]}).status_code == 404


def test_a_hundred_ticked_products_fit_the_jobs_key():
    f = Filters(q="x" * 100, company="y" * 100, sort="-in_stock", ids=tuple(uuid.uuid4() for _ in range(100)))
    assert len(f.encode().encode()) < 2400  # the key is in a unique index, whose entries stop near 2,700 bytes
    back = Filters.decode(f.encode())
    assert (back.ids, back.sort) == (f.ids, f.sort)  # the search and company aren't kept: the ticks replace them


@pytest.mark.parametrize(("value", "shown"), [("12.000", "12"), ("2.500", "2.5"), ("-3.000", "-3"), ("0", "0"),
                                              ("0.125", "0.125")])
def test_a_quantity_is_shown_as_counted(value, shown):
    from decimal import Decimal
    assert quantity(Decimal(value)) == shown


def test_the_file_name_is_unique_by_time_and_safe_to_save():
    assert file_name(Filters(company='A/B: "Co"'), NOW, "pdf") == "Stock A B Co 2026-10-27 18-30.pdf"
    assert file_name(Filters(company="-"), NOW, "xlsx") == "Stock 2026-10-27 18-30.xlsx"
    assert file_name(Filters(), NOW, "xlsx") == "Stock 2026-10-27 18-30.xlsx"
    assert MAX_ROWS == 1000
