"""What support can open, over the real app (D-195, issue #840): the sections the owner picked and nothing else.

The first two tests read the route table, so a new route is closed to support until someone decides otherwise. The rest call
every route as a support session with a grant. Skipped unless PG_ADMIN_URL is set.
"""

import uuid

import pytest
from sqlalchemy import text

from app.modules.identity.tests.conftest import PG_ADMIN_URL, PG_OWNER, REPO, as_user
from migrator.refdata import load
from platform_common.support_access import ROUTES, SECTIONS

from test_route_permissions_postgres import API, business_routes, fill

# Reads that no section opens to support. Files to take away: support reads on screen. The rest is the team's own business.
CLOSED = {
    "/audit-log": "who did what is the owner's",
    "/audit-log/exports/{job_id}": "a file",
    "/support-grants": "the owner's side of this",
    "/members": "names and emails of the team",
    "/support/requests": "answered on the team site, not here",
    "/support/requests/{request_id}": "answered on the team site, not here",
    "/closure": "closing the business",
    "/data-exports/latest": "a file with everything",
    "/data-exports/{job_id}": "a file with everything",
    "/home": "covers every section at once; the support view has its own first page",
    "/jobs": "jobs of every section",
    "/jobs/{job_id}": "jobs of every section",
    "/invoicing-plan": "what they pay",
    "/plan-change-preview": "what they would pay",
    "/product-imports/{import_id}": "a step of changing products",
    "/products/import-template": "a file",
    "/uploads/own-invoices-template": "a file",
    "/uploads/{upload_id}/preview": "a file",
    "/purchase-files/{file_id}/preview": "a file",
    "/purchase-invoices/{review_id}/preview": "a file",
    "/own-ai-files/{file_id}/preview": "a file",
    "/drafts/{draft_id}": "a draft opens in its editor",
    "/drafts/{draft_id}/preview/{job_id}": "a file",
    "/documents/{document_id}/pdf/{job_id}": "a file",
    "/returns/{instance_id}/changes": "a step of marking a return filed",
    "/returns/{instance_id}/lock-file": "a file",
    "/returns/{instance_id}/exports/{job_id}": "a file",
    "/returns/{instance_id}/worksheet/excel": "a file",
    "/returns/{instance_id}/worksheet/pdf/{job_id}": "a file",
    "/period-files/{export_id}": "a file",
    "/annual-returns/{fy}/excel": "a file",
}
B = "/b/{business_id}"
# Lists that answer 404 here for a reason of their own: no customer named, payouts switched off, no business details saved.
EMPTY_HERE = {f"{B}/receivables/invoices", f"{B}/payouts", f"{B}/profile"}
SUPPORT = "sam-support"


def test_every_read_is_either_in_a_section_or_closed_on_purpose():
    reads = {route.path for route, method in business_routes() if method == "GET"}
    assert reads == set(ROUTES) | {B + path for path in CLOSED}
    assert not set(ROUTES) & {B + path for path in CLOSED}


def test_every_section_opens_something():
    assert {s for r in ROUTES.values() for s in r.sections} == set(SECTIONS)


@pytest.fixture()
def shared(pg_client):
    """share(*sections) -> the business, with a live grant covering them for a signed-in support user."""
    client, _ = pg_client
    with PG_OWNER["engine"].connect() as c:
        load(c.connection.driver_connection, REPO / "refdata")
    made = client.post(f"{API}/identity/tenants", json={"name": "Shared Co"}, headers=as_user("owner-1"))
    business = made.json()["id"]
    with PG_OWNER["engine"].begin() as c:
        me = c.execute(text("select identity.dev_ensure_user(:s)"), {"s": SUPPORT}).scalar()
        c.execute(text("update identity.users set is_support = true, totp_enabled_at = now() where id = :u"), {"u": me})
        owner = c.execute(text("select created_by from identity.businesses where id = :b"), {"b": business}).scalar()

    def share(*sections):
        with PG_OWNER["engine"].begin() as c:
            c.execute(text("update identity.support_grants set revoked_at = now() where business_id = :b and revoked_at is null"),
                      {"b": business})
            c.execute(text("insert into identity.support_grants (id, business_id, granted_by, expires_at, sections)"
                           " values (gen_random_uuid(), :b, :o, now() + interval '1 hour', cast(:s as text[]))"),
                      {"b": business, "o": owner, "s": list(sections)})
        return business

    return client, share


def last_view(business):
    with PG_OWNER["engine"].begin() as c:
        return c.execute(text("select data from platform.audit_log where business_id = :b and action = 'support.view'"
                              " order by at desc, id desc limit 1"), {"b": business}).scalar_one()


def call(client, method, path, business):
    return client.request(method, fill(API + path, business), headers={**as_user(SUPPORT), "Idempotency-Key": uuid.uuid4().hex,
                                                                       "If-Match": "1"},
                          json=None if method == "GET" else {})


pytestmark_pg = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")


@pytestmark_pg
@pytest.mark.parametrize("section", list(SECTIONS))
def test_a_section_opens_its_own_reads_and_no_others(shared, section):
    client, share = shared
    business = share(section)
    wrong = []
    for route, method in business_routes():
        if method != "GET":
            continue
        r = call(client, method, route.path, business)
        opened = "refused" not in last_view(business)
        if opened != (route.path in ROUTES and section in ROUTES[route.path].sections):
            wrong.append((route.path, "opened" if opened else "refused"))
        if not opened and (r.status_code, r.json()["error"]["code"]) != (404, "not_found"):
            wrong.append((route.path, r.status_code, r.text))
        if opened and r.status_code not in (200, 404, 422):  # 404 and 422: this test asks for made-up records and periods
            wrong.append((route.path, r.status_code, r.text[:200]))
        if opened and "{" not in route.path.replace(B, "") and route.path not in EMPTY_HERE and r.status_code == 404:
            wrong.append((route.path, "a list the owner shared answered 404"))
    assert wrong == []


@pytestmark_pg
def test_support_writes_nothing_even_with_every_section(shared):
    client, share = shared
    business = share(*SECTIONS)
    writes = [(route, method) for route, method in business_routes() if method != "GET"]
    assert len(writes) > 50
    wrong = []
    for route, method in writes:
        r = call(client, method, route.path, business)
        if r.status_code != 404 or last_view(business).get("refused") is not True:
            wrong.append((method, route.path, r.status_code))
    assert wrong == []


@pytestmark_pg
def test_a_grant_with_no_sections_opens_nothing_and_a_change_counts_from_the_next_request(shared):
    client, share = shared
    business = share()
    assert all(call(client, "GET", path, business).status_code == 404 for path in (f"{B}/customers", f"{B}/profile", f"{B}/channels"))
    share("customers")
    assert call(client, "GET", f"{B}/customers", business).status_code == 200
    share("products")
    assert call(client, "GET", f"{B}/customers", business).status_code == 404
    assert call(client, "GET", f"{B}/products", business).status_code == 200


@pytestmark_pg
def test_a_section_taken_back_between_the_two_steps_is_refused(shared, monkeypatch):
    from platform_common import uow as uow_mod

    client, share = shared
    business = share("customers")
    record = uow_mod._record_support_view

    def then_change(uow, request, admitted):
        record(uow, request, admitted)
        with PG_OWNER["engine"].begin() as c:
            c.execute(text("update identity.support_grants set sections = '{products}' where business_id = :b"), {"b": business})

    monkeypatch.setattr(uow_mod, "_record_support_view", then_change)
    assert call(client, "GET", f"{B}/customers", business).status_code == 404
