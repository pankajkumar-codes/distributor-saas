"""The business's invoicing switch (#814): on for every business; while off nothing new is made, what was issued stays,
and numbering carries on where it was once it is on again.

Made-up data. Skipped unless PG_ADMIN_URL points at a disposable server.
"""

import re

import pytest
from sqlalchemy import text

from .conftest import PG_ADMIN_URL, as_user
from .test_cancel_postgres import MISTAKE, cancel
from .test_credit_notes_postgres import invoice, note, returned, state
from .test_debit_notes_postgres import by_value, debit
from .test_drafts_api_postgres import create, draft_body
from .test_finalize_live_postgres import flip_live, live  # noqa: F401
from .test_finalize_postgres import fin, ready_draft, shop, switch  # noqa: F401
from .test_payments_postgres import pay, payments_switch

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")


def turn(pg, biz, on, sub="alice"):
    url, who = f"/api/v1/b/{biz}/profile", as_user(sub)
    seen = pg.client.get(url, headers=who).json()
    return pg.client.patch(url, json={"invoicing_enabled": on}, headers={**who, "If-Match": str(seen.get("version", 1))})


def numbering(pg, biz, sub="alice"):
    return pg.client.get(f"/api/v1/b/{biz}/numbering", headers=as_user(sub)).json()


def checklist(pg, biz):
    return [i["key"] for i in pg.client.get(f"/api/v1/b/{biz}/home", headers=as_user("alice")).json()["checklist"]["items"]]


def refused(r):
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "invoicing_off"
    return True


def made(pg, biz):
    with pg.owner.connect() as c:
        return c.execute(text("select (select count(*) from sales.documents where business_id = :b),"
                              " (select count(*) from sales.document_cancellations where business_id = :b),"
                              " (select count(*) from sales.drafts where business_id = :b)"), {"b": biz}).one()


def count(doc):
    return int(re.search(r"\d+$", doc["doc_number"]).group())


def test_every_business_starts_with_invoicing_on_and_the_change_is_audited(shop):  # noqa: F811
    pg, biz, _ = shop
    assert numbering(pg, biz)["invoicing"] is True
    r = turn(pg, biz, False, sub="adam")
    assert r.status_code == 200 and r.json()["profile"]["invoicing_enabled"] is False, r.text
    assert numbering(pg, biz)["invoicing"] is False
    with pg.owner.connect() as c:
        data = c.execute(text("select data from platform.audit_log where action = 'business.profile_update'"
                              " order by id desc limit 1")).scalar()
    assert data == {"fields": ["invoicing_enabled"], "invoicing_enabled": False}


def test_only_an_owner_or_admin_of_that_business_can_change_it(shop):  # noqa: F811
    pg, biz, other = shop
    for sub in ("bill", "cathy", "bob"):
        assert turn(pg, biz, False, sub=sub).status_code == 404
    assert turn(pg, biz, False).status_code == 200
    assert numbering(pg, other, sub="bob")["invoicing"] is True  # another business keeps its own


def test_while_off_nothing_new_is_made(shop):  # noqa: F811
    pg, biz, _ = shop
    switch(pg, True)
    inv, d = invoice(pg, biz), ready_draft(pg, biz)
    line = state(pg, biz, inv["id"]).json()["lines"][0]["original_line_id"]
    body = draft_body(d["lines"][0]["product_id"], customer_id=d["customer_id"])
    before = made(pg, biz)
    assert turn(pg, biz, False).status_code == 200
    assert refused(create(pg, biz, body))
    assert refused(pg.client.put(f"/api/v1/b/{biz}/drafts/{d['id']}", json=body,
                                 headers={**as_user("alice"), "If-Match": str(d["version"])}))
    assert refused(fin(pg, biz, d))
    assert refused(note(pg, biz, inv["id"], returned(line, "1")))
    assert refused(debit(pg, biz, inv["id"], by_value(line, "1.00")))
    assert refused(cancel(pg, biz, inv["id"], MISTAKE))
    assert made(pg, biz) == before


def test_while_off_what_was_issued_stays_and_takes_payments(shop):  # noqa: F811
    pg, biz, _ = shop
    switch(pg, True)
    payments_switch(pg, True)
    d = ready_draft(pg, biz)
    done = fin(pg, biz, d).json()
    kept = ready_draft(pg, biz)
    assert turn(pg, biz, False).status_code == 200
    who = as_user("alice")
    assert [x["id"] for x in pg.client.get(f"/api/v1/b/{biz}/documents", headers=who).json()["documents"]] == [done["id"]]
    assert pg.client.get(f"/api/v1/b/{biz}/documents/{done['id']}", headers=who).status_code == 200
    assert pay(pg, biz, done["id"], "1.00").status_code == 201
    assert fin(pg, biz, d).json()["id"] == done["id"]  # a retry of one already issued still answers with it
    assert pg.client.get(f"/api/v1/b/{biz}/drafts/{kept['id']}", headers=who).status_code == 200
    gone = pg.client.delete(f"/api/v1/b/{biz}/drafts/{kept['id']}", headers={**who, "If-Match": str(kept["version"])})
    assert gone.status_code == 204, gone.text


def test_live_invoices_still_count_in_returns_and_numbers_carry_on(live):  # noqa: F811
    pg, biz = live
    flip_live(pg, True)
    first = fin(pg, biz, ready_draft(pg, biz)).json()
    waiting = ready_draft(pg, biz)
    lines = text("select count(*) from sales.v_filing_lines where business_id = :b")
    with pg.owner.connect() as c:
        counted = c.execute(lines, {"b": biz}).scalar()
    assert counted > 0
    assert turn(pg, biz, False).status_code == 200
    with pg.owner.connect() as c:
        assert c.execute(lines, {"b": biz}).scalar() == counted
    assert turn(pg, biz, True).status_code == 200
    second = fin(pg, biz, waiting)
    assert second.status_code == 200, second.text
    assert count(second.json()) == count(first) + 1


def test_home_asks_for_a_product_and_a_customer_only_while_invoicing_is_on(shop):  # noqa: F811
    pg, biz, _ = shop
    assert {"first_product", "first_customer"} <= set(checklist(pg, biz))
    assert turn(pg, biz, False).status_code == 200
    assert checklist(pg, biz) == ["business_profile", "filing_frequency", "marketplaces", "invite_ca_or_teammate"]


def test_a_business_that_is_not_a_regular_taxpayer_makes_no_invoice(shop):  # noqa: F811  (#869)
    pg, biz, _ = shop
    d = ready_draft(pg, biz)
    url, who = f"/api/v1/b/{biz}/profile", as_user("alice")
    seen = pg.client.get(url, headers=who).json()
    assert seen["taxpayer_type"] is None  # signed up before the question: works as before
    r = pg.client.patch(url, json={"taxpayer_type": "composition"}, headers={**who, "If-Match": str(seen["version"])})
    assert r.status_code == 200, r.text
    before = made(pg, biz)
    for attempt in (fin(pg, biz, d), create(pg, biz, draft_body(d["lines"][0]["product_id"]))):
        assert attempt.status_code == 409 and attempt.json()["error"]["code"] == "taxpayer_type_not_supported", attempt.text
    assert made(pg, biz) == before
    again = pg.client.get(url, headers=who).json()
    pg.client.patch(url, json={"taxpayer_type": "regular"}, headers={**who, "If-Match": str(again["version"])})
    assert fin(pg, biz, d, version=d["version"]).status_code == 200
