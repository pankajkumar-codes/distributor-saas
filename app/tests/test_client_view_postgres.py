"""GET /me/clients, the client view for accountants (docs/CA_WORKSPACE.md, issue #598, D-135).

Carol is the accountant: CA in three businesses, Billing in a fourth, deactivated in a fifth, never in a sixth.
"""

import uuid
from datetime import datetime

import pytest
from sqlalchemy import text

# `pg` (a fresh copy of the migrated database per test, as app_rw) comes from the filing suite via conftest.py.
from app.modules.filing.tests.conftest import PG_ADMIN_URL, as_user, new_business, scalar
from app.modules.filing.tests.test_periods_postgres import choose, lock

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")


def switch(pg, on: bool):
    with pg.owner.connect() as c:
        c.execute(text("update refdata.values set value = :v where key = 'workspace.clients.enabled'"),
                  {"v": "true" if on else "false"})  # fmt: skip
        c.execute(
            text("insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)"
                 " values (:i, 'test', '{}', 0, 0, 1)"),
            {"i": uuid.uuid4()},
        )  # fmt: skip


def member(pg, bid, sub, role, status="active"):
    with pg.owner.connect() as c:
        uid = c.execute(text("select identity.dev_ensure_user(:s)"), {"s": sub}).scalar()
        c.execute(
            text("insert into identity.memberships (id, business_id, user_id, role, status)"
                 " values (:i, :b, :u, :r, :st)"),
            {"i": uuid.uuid4(), "b": bid, "u": uid, "r": role, "st": status},
        )  # fmt: skip


def rename(pg, bid, name):
    with pg.owner.connect() as c:
        c.execute(text("update business.profiles set trade_name = :n where business_id = :b"), {"n": name, "b": bid})


@pytest.fixture()
def world(pg):
    from app import api as app_api
    from platform_common.clock import IST, FrozenClock, get_clock

    app_api.app.dependency_overrides[get_clock] = lambda: FrozenClock(datetime(2026, 11, 15, 12, 0, tzinfo=IST))
    b = {}
    b["monthly"] = new_business(pg, "alice")  # monthly from October
    choose(pg, b["monthly"], "monthly", sub="alice")
    b["quarterly"] = new_business(pg, "bob")  # quarterly from October
    choose(pg, b["quarterly"], "quarterly", sub="bob")
    b["unset"] = new_business(pg, "erin")  # no filing frequency yet
    b["billing"] = new_business(pg, "dave")
    b["left"] = new_business(pg, "frank")
    b["stranger"] = new_business(pg, "gita")
    for key, name in [("monthly", "Mehta Textiles"), ("quarterly", "Sen Handlooms"), ("unset", "Paul Crafts"),
                      ("billing", "Das Pharma"), ("left", "Roy Spices"), ("stranger", "Kar Books")]:  # fmt: skip
        rename(pg, b[key], name)
    for key in ("monthly", "quarterly", "unset"):
        member(pg, b[key], "carol", "ca")
    member(pg, b["billing"], "carol", "billing")
    member(pg, b["left"], "carol", "ca", status="deactivated")
    return pg, b


def get(pg, sub="carol"):
    return pg.client.get("/api/v1/me/clients", headers=as_user(sub))


def test_off_by_default_is_a_404_and_the_feature_flag_says_false(world):
    pg, _ = world
    r = get(pg)
    assert r.status_code == 404, r.text
    me = pg.client.get("/api/v1/me/businesses", headers=as_user("carol")).json()
    assert me["features"] == {"client_workspace": False}


def test_signed_out_is_401_whatever_the_switch(world):
    pg, _ = world
    switch(pg, True)
    assert pg.client.get("/api/v1/me/clients").status_code == 401


def test_the_accountant_sees_only_her_ca_businesses_with_due_returns(world):
    pg, b = world
    switch(pg, True)
    assert pg.client.get("/api/v1/me/businesses", headers=as_user("carol")).json()["features"] == {"client_workspace": True}
    r = get(pg)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["today"] == "2026-11-15" and body["truncated"] is False
    ids = [c["business_id"] for c in body["clients"]]
    # Billing has no returns.view; a deactivated membership and a business never joined are not hers.
    assert ids == [str(b["monthly"]), str(b["quarterly"]), str(b["unset"])]
    for other in ("billing", "left", "stranger"):
        assert str(b[other]) not in r.text
    for name in ("Das Pharma", "Roy Spices", "Kar Books"):
        assert name not in r.text

    monthly, quarterly, unset = body["clients"]
    # Monthly from October: October's GSTR-1 (due 11-11) is late; October's GSTR-3B (20-11) is next, in 5 days.
    assert monthly["display_name"] == "Mehta Textiles" and monthly["role"] == "ca"
    assert monthly["filing_frequency"] == "monthly" and monthly["status"] == "overdue"
    assert monthly["overdue_count"] == 1
    assert [(o["form_name"], o["period_label"], o["due_date"]) for o in monthly["overdue"]] == [("GSTR-1", "Oct 2026", "2026-11-11")]
    assert (monthly["next_due"]["form_name"], monthly["next_due"]["period_label"], monthly["next_due"]["due_date"]) == (
        "GSTR-3B", "Oct 2026", "2026-11-20")  # fmt: skip
    assert monthly["days_to_next_due"] == 5
    # Quarterly from October: the October IFF (13-11) is late; October's PMT-06 (25-11) is next.
    assert quarterly["filing_frequency"] == "quarterly" and quarterly["status"] == "overdue"
    assert [(o["form"], o["due_date"]) for o in quarterly["overdue"]] == [("IFF", "2026-11-13")]
    assert (quarterly["next_due"]["form"], quarterly["next_due"]["due_date"]) == ("PMT06", "2026-11-25")
    assert unset["status"] == "setup_needed" and unset["filing_frequency"] is None and unset["next_due"] is None


def test_nothing_is_written_not_even_the_return_rows(world):
    pg, b = world
    switch(pg, True)
    before = scalar(pg.owner, "select count(*) from filing.return_instances")
    audit = scalar(pg.owner, "select count(*) from platform.audit_log")
    assert get(pg).status_code == 200
    assert scalar(pg.owner, "select count(*) from filing.return_instances") == before
    assert scalar(pg.owner, "select count(*) from platform.audit_log") == audit
    # Sen Handlooms' returns were never opened, so the view worked them out without rows.
    q = next(c for c in get(pg).json()["clients"] if c["business_id"] == str(b["quarterly"]))
    assert q["next_due"]["instance_id"] is None


def test_a_filed_return_is_done_and_an_unlocked_one_is_not(world):
    pg, b = world
    switch(pg, True)
    rows = pg.client.get(f"/api/v1/b/{b['monthly']}/returns", params={"fy": "2026-27"}, headers=as_user("carol")).json()
    gstr1_oct = next(x for x in rows["returns"] if x["form"] == "GSTR1" and x["period"] == "2026-10")
    lock(pg, b["monthly"], gstr1_oct["instance_id"])
    m = next(c for c in get(pg).json()["clients"] if c["business_id"] == str(b["monthly"]))
    assert m["overdue_count"] == 0 and m["status"] == "due_soon" and m["days_to_next_due"] == 5
    assert m["next_due"]["instance_id"] is not None  # the row the returns list made
    lock(pg, b["monthly"], gstr1_oct["instance_id"], status="unlocked", event="unlocked")
    m = next(c for c in get(pg).json()["clients"] if c["business_id"] == str(b["monthly"]))
    assert m["overdue_count"] == 1 and m["status"] == "overdue"


def test_a_business_missing_from_the_membership_check_is_left_out(world, monkeypatch):
    """Defence in depth: even if the membership list named a business she is not in, the per-business check
    (identity.auth_resolve, as on every /b route) refuses it and nothing of it is returned."""
    pg, b = world
    switch(pg, True)
    from app.modules.identity.interface import MembershipCard
    from app.workspace import api as ws

    real = ws.list_my_businesses

    def forged(tx, user_id):
        return [*real(tx, user_id), MembershipCard(b["stranger"], "Kar Books", None, "ca"),
                MembershipCard(b["left"], "Roy Spices", None, "ca")]  # fmt: skip

    monkeypatch.setattr(ws, "list_my_businesses", forged)
    r = get(pg)
    assert r.status_code == 200
    assert {c["business_id"] for c in r.json()["clients"]} == {str(b["monthly"]), str(b["quarterly"]), str(b["unset"])}
    assert "Kar Books" not in r.text and "Roy Spices" not in r.text


def test_an_owner_sees_her_own_business_and_someone_with_none_gets_an_empty_list(world):
    pg, b = world
    switch(pg, True)
    alice = get(pg, "alice").json()["clients"]
    assert [(c["business_id"], c["role"]) for c in alice] == [(str(b["monthly"]), "owner")]
    assert get(pg, "nobody").json()["clients"] == []


def test_the_cap_cuts_the_list_and_says_so(world):
    pg, _ = world
    switch(pg, True)
    with pg.owner.connect() as c:
        c.execute(text("update refdata.values set value = '2' where key = 'workspace.clients.max'"))
        c.execute(text("insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)"
                       " values (:i, 'test', '{}', 0, 0, 1)"), {"i": uuid.uuid4()})  # fmt: skip
    body = get(pg).json()
    assert body["truncated"] is True and len(body["clients"]) == 2


def test_the_role_is_checked_again_for_each_business(world, monkeypatch):
    """A list that still says CA for a business where she is now Billing shows nothing of it."""
    pg, b = world
    switch(pg, True)
    from app.modules.identity.interface import MembershipCard
    from app.workspace import api as ws

    real = ws.list_my_businesses
    monkeypatch.setattr(ws, "list_my_businesses",
                        lambda tx, u: [*real(tx, u), MembershipCard(b["billing"], "Das Pharma", None, "ca")])  # fmt: skip
    r = get(pg)
    assert str(b["billing"]) not in r.text and "Das Pharma" not in r.text


def test_one_failing_business_is_named_unavailable_and_the_rest_still_show(world, monkeypatch):
    pg, b = world
    switch(pg, True)
    from app.modules.filing import client_status as cs

    real = cs._expected

    def flaky(tx, gstin, today):
        if tx.execute(text("select current_setting('app.tenant_id')")).scalar() == str(b["quarterly"]):
            raise RuntimeError("a refdata gap")
        return real(tx, gstin, today)

    monkeypatch.setattr(cs, "_expected", flaky)
    r = get(pg)
    assert r.status_code == 200
    by_id = {c["business_id"]: c for c in r.json()["clients"]}
    assert by_id[str(b["quarterly"])]["status"] == "unavailable" and by_id[str(b["quarterly"])]["next_due"] is None
    assert by_id[str(b["monthly"])]["status"] == "overdue"


def test_a_broken_tenant_check_is_never_hidden_as_unavailable(world, monkeypatch):
    """Only the business's own data may fall back to "unavailable"; an error in the membership check is a 500."""
    pg, _ = world
    switch(pg, True)
    from platform_common import uow as uow_mod

    real = uow_mod._resolve
    calls = {"n": 0}

    def broken(uow, caller, business_id):
        if business_id is not None:
            calls["n"] += 1
            raise RuntimeError("principal resolver returned a principal for another business or user")
        return real(uow, caller, business_id)

    monkeypatch.setattr(uow_mod, "_resolve", broken)
    assert get(pg).status_code == 500 and calls["n"] == 1
