"""Stock tracking turned off (#800): every business starts that way. Invoices, cancels, credit and debit notes write no
stock entries and say nothing about stock; turning it on starts afresh.

Made-up data. Skipped unless PG_ADMIN_URL points at a disposable server.
"""

import uuid

import pytest
from sqlalchemy import text

from .conftest import PG_ADMIN_URL, as_user
from .test_cancel_postgres import MISTAKE, cancel
from .test_credit_notes_postgres import invoice, note, state
from .test_debit_notes_postgres import debit, more_goods
from .test_finalize_live_postgres import flip_live, live  # noqa: F401
from .test_finalize_postgres import fin, ready_draft, shop, switch  # noqa: F401
from .test_stock_sales_postgres import codes, draft, product

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")


@pytest.fixture()
def off(shop):  # noqa: F811
    """The shop with stock off, as every business starts (the shared fixture turns it on for the stock tests)."""
    pg, biz, other = shop
    with pg.owner.begin() as c:
        c.execute(text("update business.profiles set stock_since = null where business_id = :b"), {"b": biz})
    return pg, biz, other


def movements(pg, biz):
    with pg.owner.connect() as c:
        return c.execute(text("select kind from catalog.stock_movements where business_id = :b"), {"b": biz}).all()


def test_a_new_business_starts_with_stock_off(shop):  # noqa: F811
    pg, _, other = shop  # `other` is a plain new business
    got = pg.client.get(f"/api/v1/b/{other}/profile", headers=as_user("bob")).json()
    assert got["stock_tracking"] is False and got["stock_since"] is None


def test_while_off_an_invoice_says_nothing_about_stock_and_takes_none_out(off):
    pg, biz, _ = off
    switch(pg, True)
    p = product(pg, biz)
    d = draft(pg, biz, p, quantity="4")
    assert [c for c, _ in codes(d) if c in ("no_stock", "low_stock")] == []
    r = fin(pg, biz, d)
    assert r.status_code == 200, r.text
    assert movements(pg, biz) == []
    detail = pg.client.get(f"/api/v1/b/{biz}/documents/{r.json()['id']}", headers=as_user("alice")).json()
    assert detail["stock_movements"] == 0
    assert cancel(pg, biz, r.json()["id"], MISTAKE).status_code == 200
    assert movements(pg, biz) == []


def test_while_off_notes_move_no_stock_and_a_return_needs_no_stock_choice(off):
    pg, biz, _ = off
    switch(pg, True)
    inv = invoice(pg, biz, qty="4", price="10.00")
    line = state(pg, biz, inv["id"]).json()["lines"][0]["original_line_id"]
    back = note(pg, biz, inv["id"], {"reason": "goods_returned", "lines": [{"original_line_id": line, "quantity": "1"}]})
    assert back.status_code == 201, back.text
    written_off = note(pg, biz, inv["id"], {"reason": "goods_returned", "stock_treatment": "write_off",
                                            "lines": [{"original_line_id": line, "quantity": "1"}]})
    assert written_off.status_code == 201, written_off.text
    assert debit(pg, biz, inv["id"], more_goods(line, "1")).status_code == 201
    assert movements(pg, biz) == []


def test_with_stock_on_a_return_still_needs_the_stock_choice(shop):  # noqa: F811
    pg, biz, _ = shop
    switch(pg, True)
    inv = invoice(pg, biz, qty="4", price="10.00")
    line = state(pg, biz, inv["id"]).json()["lines"][0]["original_line_id"]
    r = note(pg, biz, inv["id"], {"reason": "goods_returned", "lines": [{"original_line_id": line, "quantity": "1"}]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "stock_treatment_required"


def test_an_invoice_from_before_stock_was_turned_on_gives_nothing_back_when_cancelled(off):
    """Turning stock on starts afresh: cancelling an invoice issued while it was off writes no reversal."""
    pg, biz, _ = off
    switch(pg, True)
    p = product(pg, biz)
    r = fin(pg, biz, draft(pg, biz, p, quantity="2"))
    version = pg.client.get(f"/api/v1/b/{biz}/profile", headers=as_user("alice")).json()["version"]
    on = pg.client.patch(f"/api/v1/b/{biz}/profile", json={"stock_tracking": True},
                         headers={**as_user("alice"), "If-Match": str(version)})
    assert on.status_code == 200, on.text
    assert cancel(pg, biz, r.json()["id"], MISTAKE, key=uuid.uuid4().hex).status_code == 200
    assert movements(pg, biz) == []
