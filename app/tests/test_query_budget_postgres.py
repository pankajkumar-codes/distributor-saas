"""Query budgets for the busiest pages (production-ready item 6, #752).

A page of 12 rows must run the same number of SQL statements as a page of 2. A query inside a loop over the rows (an
N+1) makes the count grow with the rows, and this test fails. #492 was one such case (26 identical refdata queries per
invoice save), found only by a load test.

Made-up data. Skipped unless PG_ADMIN_URL points at a disposable server.
"""

import uuid

import pytest
from sqlalchemy import event

from app.modules.filing.tests.conftest import PG_ADMIN_URL, as_user, new_business
from app.modules.sales.tests.test_drafts_api_postgres import create, draft_body, make_customer, make_product
from app.modules.sales.tests.test_finalize_postgres import fin, ready_draft, switch

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")

# Each page asks for 25 rows, more than the most seeded, so every row is on the page being counted.
PAGES = {
    "invoices": "/api/v1/b/{b}/documents?limit=25",
    "drafts": "/api/v1/b/{b}/drafts?limit=25",
    "products": "/api/v1/b/{b}/products?limit=25",
    "customers": "/api/v1/b/{b}/customers?limit=25",
    "home": "/api/v1/b/{b}/home",
    "returns": "/api/v1/b/{b}/returns",
}


def _statements(pg, path: str) -> int:
    seen = []

    def count(conn, cursor, statement, *_):  # noqa: ARG001
        seen.append(statement)

    event.listen(pg.app_rw, "before_cursor_execute", count)
    try:
        r = pg.client.get(path, headers=as_user("alice"))
    finally:
        event.remove(pg.app_rw, "before_cursor_execute", count)
    assert r.status_code == 200, (path, r.text)
    return len(seen)


def _add(pg, biz, invoices: int, drafts: int):
    for _ in range(invoices):
        r = fin(pg, biz, ready_draft(pg, biz))
        assert r.status_code == 200, r.text
    for _ in range(drafts):
        p = make_product(pg, biz, code=f"D-{uuid.uuid4().hex[:6]}", hsn="340111")
        r = create(pg, biz, draft_body(p, customer_id=make_customer(pg, biz)))
        assert r.status_code == 201, r.text


@pytest.fixture()
def counts(pg):
    biz = new_business(pg, "alice")
    switch(pg, True)
    try:
        _add(pg, biz, invoices=2, drafts=2)
        for path in PAGES.values():  # the first read of a process loads refdata once; leave that out of the count
            _statements(pg, path.format(b=biz))
        few = {name: _statements(pg, path.format(b=biz)) for name, path in PAGES.items()}
        _add(pg, biz, invoices=10, drafts=10)
        many = {name: _statements(pg, path.format(b=biz)) for name, path in PAGES.items()}
        yield few, many
    finally:
        switch(pg, False)


def test_no_page_runs_more_queries_for_more_rows(counts):
    few, many = counts
    grew = {name: (few[name], many[name]) for name in PAGES if many[name] != few[name]}
    assert not grew, f"statements per request grew with the rows (2 rows -> 12 rows): {grew}"


def test_every_page_stays_inside_a_small_budget(counts):
    """A ceiling, so a page can't quietly grow a long fixed list of queries either. On 2026-12-25: invoices 8,
    drafts 6, products 7, customers 7, home 12, returns 10 (the business and permission checks included). Raise it
    only with a reason in the PR."""
    _, many = counts
    over = {name: n for name, n in many.items() if n > 20}
    assert not over, f"more than 20 statements in one request: {over}"
