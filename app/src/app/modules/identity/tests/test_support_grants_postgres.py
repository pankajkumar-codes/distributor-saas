"""Support grants: the owner's side (LLD-2 §6.1, NF-1) and support's own list (§6.2), on
PostgreSQL as app_rw with FORCE row-level security. Callers are X-Debug-User users.

Skipped unless PG_ADMIN_URL points at a disposable server.
"""

import json
import threading
import uuid
from datetime import datetime, timedelta

import pytest

from .conftest import PG_ADMIN_URL, PG_OWNER, REPO
from .test_team_api_postgres import H, actions, join, owner_sql
from .test_team_api_postgres import team as team_env  # noqa: F401  (a fixture)

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")


@pytest.fixture()
def team(team_env):  # noqa: F811
    """The team routes' database plus refdata (support.grant_hours), loaded as the
    migrator does."""
    from migrator.refdata import load

    with PG_OWNER["engine"].connect() as c:
        load(c.connection.driver_connection, REPO / "refdata")
    return team_env


def url(tid, path=""):
    return f"/api/v1/b/{tid}/support-grants{path}"


def give(client, tid, reason=None, by="alice", sections=("returns",)):
    body = {"sections": list(sections)} | ({} if reason is None else {"reason": reason})
    return client.post(url(tid), json=body, headers=H(by))


def grants(client, tid, by="alice"):
    r = client.get(url(tid), headers=H(by))
    assert r.status_code == 200, r.text
    return r.json()["grants"]


def test_an_owner_gives_access_for_the_refdata_hours_and_it_is_audited(team):
    client, _, _, tid = team
    r = give(client, tid, reason="  Invoice PDF looks wrong  ")
    assert r.status_code == 201, r.text
    g = r.json()
    assert (g["status"], g["reason"], g["ended_at"], g["pages_viewed"]) == (
        "active",
        "Invoice PDF looks wrong",
        None,
        0,
    )
    assert g["given_by"]["name"]
    length = datetime.fromisoformat(g["expires_at"]) - datetime.fromisoformat(g["given_at"])
    assert timedelta(hours=24) - timedelta(seconds=5) < length <= timedelta(hours=24)  # support.grant_hours
    [row] = owner_sql(
        "select reason, data, target_kind, target_id from platform.audit_log where action = 'support.grant' and business_id = :b",
        b=tid,
    )
    assert (row.reason, row.target_kind, str(row.target_id)) == ("Invoice PDF looks wrong", "support_grant", g["id"])
    assert set(row.data) == {"expires_at", "sections"} and row.data["sections"] == ["returns"]


def test_a_new_grant_ends_the_active_one(team):
    client, _, _, tid = team
    first = give(client, tid).json()
    second = give(client, tid).json()
    listed = grants(client, tid)
    assert [g["id"] for g in listed] == [second["id"], first["id"]]
    assert [g["status"] for g in listed] == ["active", "revoked"]
    assert listed[1]["ended_by"]["user_id"] == listed[1]["given_by"]["user_id"]
    data = owner_sql(
        "select data from platform.audit_log where action = 'support.grant' order by at desc, id desc limit 1"
    )[0].data
    assert data["replaced"] == first["id"]
    # The replaced grant's end is its own revoke row, as an owner's revoke would be.
    [revoked] = owner_sql(
        "select target_id, reason from platform.audit_log where action = 'support.revoke' and business_id = :b", b=tid
    )
    assert (str(revoked.target_id), revoked.reason) == (first["id"], "replaced")
    assert actions(tid)[-2:] == ["support.revoke", "support.grant"]


def test_two_grants_at_once_leave_one_active(team):
    client, _, _, tid = team
    results = []
    threads = [threading.Thread(target=lambda: results.append(give(client, tid).status_code)) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results == [201, 201]
    assert [g["status"] for g in grants(client, tid)].count("active") == 1


def test_revoke_ends_it_once(team):
    client, _, _, tid = team
    g = give(client, tid).json()
    r = client.post(url(tid, f"/{g['id']}/revoke"), headers=H("alice"))
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["ended_by"]["user_id"]) == ("revoked", g["given_by"]["user_id"])
    again = client.post(url(tid, f"/{g['id']}/revoke"), headers=H("alice"))
    assert (again.status_code, again.json()["error"]["code"]) == (409, "grant_ended")
    assert actions(tid).count("support.revoke") == 1


def test_an_expired_grant_reads_as_expired_and_cant_be_revoked(team):
    client, _, _, tid = team
    g = give(client, tid).json()
    owner_sql(
        "update identity.support_grants set starts_at = now() - interval '25 hours',"
        " expires_at = now() - interval '1 hour' where id = :g",
        g=g["id"],
    )
    [listed] = grants(client, tid)
    assert listed["status"] == "expired" and listed["ended_at"] == listed["expires_at"] and listed["ended_by"] is None
    r = client.post(url(tid, f"/{g['id']}/revoke"), headers=H("alice"))
    assert (r.status_code, r.json()["error"]["code"]) == (409, "grant_ended")


def request_row(tid, grant_id, route, *, minutes_ago, target=None, refused=False, method="GET"):
    """One stored request of a support session, `minutes_ago`."""
    owner_sql(
        "insert into platform.audit_log (id, business_id, user_id, support_grant_id, action, target_kind, target_id, data,"
        " request_id, at) values (gen_random_uuid(), :b, null, :g, 'support.view', 'route', cast(:t as uuid),"
        " cast(:d as jsonb), 't', now() - make_interval(secs => :s))",
        b=tid, g=grant_id, t=target, s=round(minutes_ago * 60),
        d=json.dumps({"method": method, "route_template": f"/b/{{business_id}}{route}", "object_id": target,
                      **({"refused": True} if refused else {})}),
    )


def log(client, tid, **params):
    r = client.get(f"/api/v1/b/{tid}/audit-log", params={"kind": "support", **params}, headers=H("alice"))
    assert r.status_code == 200, r.text
    return r.json()


def test_the_log_shows_one_line_for_each_page_support_opened_and_why(team):
    client, _, _, tid = team
    g = give(client, tid, reason="Can't add a customer", sections=("customers", "products")).json()["id"]
    one, two = str(uuid.uuid4()), str(uuid.uuid4())
    # A first visit to the list: the page asks for it twice and for a switch. Then a customer, another, and the list again later.
    request_row(tid, g, "/customers", minutes_ago=60)
    request_row(tid, g, "/units", minutes_ago=60)
    request_row(tid, g, "/customers", minutes_ago=57)
    request_row(tid, g, "/customers/{customer_id}", minutes_ago=56, target=one)
    request_row(tid, g, "/customers/{customer_id}", minutes_ago=56, target=one)
    request_row(tid, g, "/customers/{customer_id}", minutes_ago=55, target=two)
    request_row(tid, g, "/customers", minutes_ago=40)
    request_row(tid, g, "/documents", minutes_ago=39, refused=True)
    request_row(tid, g, "/units", minutes_ago=20)  # on its own: shown, so nothing support did goes unseen

    page = log(client, tid)
    seen = [(i["action_label"], i["target"]["href"]) for i in page["items"] if i["action"] == "support.view"]
    assert seen == [
        ("Viewed the business", None),
        ("Tried to open something you did not share", None),
        ("Viewed Customers", None),
        ("Viewed a customer", f"/b/{tid}/customers/{two}"),
        ("Viewed a customer", f"/b/{tid}/customers/{one}"),
        ("Viewed Customers", None),
    ]
    assert page["rows"] == 7 and page["has_more"] is False  # those and "Gave support access"
    for i in page["items"]:
        if i["action"] == "support.view":
            assert i["actor"]["name"] == "Support team"
            assert i["reason"] == "Access was given for: Can't add a customer" and i["details"] == {}
    assert "route_template" not in json.dumps(page) and "GET" not in json.dumps(page)
    given = next(i for i in page["items"] if i["action"] == "support.grant")
    assert given["details"]["sections"] == ["Customers", "Products and stock"]
    # Pages are counted as the log shows them; a refused attempt opened none. Every request is still stored.
    assert grants(client, tid)[0]["pages_viewed"] == 5
    assert owner_sql("select count(*) as n from platform.audit_log where action = 'support.view' and business_id = :b", b=tid)[0].n == 9
    # Paging and counting agree with the grouping.
    assert [i["at"] for n in range(4) for i in log(client, tid, limit=2, offset=2 * n)["items"]] == [i["at"] for i in page["items"]]


def test_a_visit_without_a_written_reason_says_so(team):
    client, _, _, tid = team
    g = give(client, tid).json()["id"]
    request_row(tid, g, "/returns", minutes_ago=1)
    [view] = [i for i in log(client, tid)["items"] if i["action"] == "support.view"]
    assert (view["action_label"], view["reason"]) == ("Viewed Your GST filing", "No reason was written when access was given")


def test_pages_viewed_is_counted_for_each_grant(team):
    client, _, _, tid = team
    first = give(client, tid).json()
    second = give(client, tid).json()
    for gid, n in ((first["id"], 2), (second["id"], 3)):
        for k in range(n):
            request_row(tid, gid, "/returns", minutes_ago=10 * k)
    assert {g["id"]: g["pages_viewed"] for g in grants(client, tid)} == {first["id"]: 2, second["id"]: 3}


def change(client, tid, gid, sections, by="alice"):
    return client.put(url(tid, f"/{gid}/sections"), json={"sections": sections}, headers=H(by))


@pytest.mark.parametrize("body", [{}, {"sections": []}, {"sections": ["everything"]}, {"sections": "customers"}])
def test_access_needs_at_least_one_known_section(team, body):
    client, _, _, tid = team
    assert client.post(url(tid), json=body, headers=H("alice")).status_code == 422
    assert grants(client, tid) == []


def test_the_owner_changes_what_support_can_see_and_it_is_audited(team):
    client, _, mail, tid = team
    support_user()
    g = give(client, tid, sections=("products", "customers")).json()
    assert g["sections"] == ["customers", "products"]  # one order, however they were ticked
    r = change(client, tid, g["id"], ["invoices", "customers"])
    assert r.status_code == 200, r.text
    assert r.json()["sections"] == ["customers", "invoices"] and r.json()["expires_at"] == g["expires_at"]
    assert support_grants(client).json()["grants"][0]["sections"] == ["customers", "invoices"]
    assert change(client, tid, g["id"], ["customers", "invoices"]).status_code == 200  # the same again: no second entry
    [row] = owner_sql("select data, target_id from platform.audit_log where action = 'support.sections_change' and business_id = :b", b=tid)
    assert str(row.target_id) == g["id"]
    assert row.data == {"sections": ["customers", "invoices"], "previous_sections": ["customers", "products"]}
    assert change(client, tid, g["id"], []).status_code == 422
    join(client, mail, tid, "bob", "admin")
    for who in ("bob", SUPPORT):  # only an owner changes it: not an admin, not support itself
        assert change(client, tid, g["id"], ["settings"], by=who).status_code == 404
    client.post(url(tid, f"/{g['id']}/revoke"), headers=H("alice"))
    ended = change(client, tid, g["id"], ["settings"])
    assert (ended.status_code, ended.json()["error"]["code"]) == (409, "grant_ended")
    assert grants(client, tid)[0]["sections"] == ["customers", "invoices"]


def test_another_businesss_grant_cannot_be_changed(team):
    client, _, _, tid = team
    other = client.post("/api/v1/identity/tenants", json={"name": "Bob Co"}, headers=H("bob")).json()["id"]
    theirs = give(client, other, by="bob").json()
    for gid in (theirs["id"], str(uuid.uuid4()), "junk"):
        assert change(client, tid, gid, ["settings"]).status_code == 404
    assert grants(client, other, by="bob")[0]["sections"] == ["returns"]


def test_access_given_before_sections_existed_opens_nothing_until_the_owner_chooses(team):
    client, _, _, tid = team
    support_user()
    g = give(client, tid, sections=("customers",)).json()
    owner_sql("update identity.support_grants set sections = default where id = :g", g=g["id"])
    assert grants(client, tid)[0]["sections"] == [] == support_grants(client).json()["grants"][0]["sections"]
    assert client.get(f"/api/v1/b/{tid}/audit-log", headers=H(SUPPORT)).status_code == 404
    assert change(client, tid, g["id"], ["customers"]).json()["sections"] == ["customers"]


@pytest.mark.parametrize(("role", "can_list"), [("admin", True), ("billing", False), ("ca", False)])
def test_only_the_owner_gives_or_revokes_and_owner_or_admin_lists(team, role, can_list):
    client, _, mail, tid = team
    join(client, mail, tid, "bob", role)
    g = give(client, tid).json()
    assert give(client, tid, by="bob").status_code == 404
    assert client.post(url(tid, f"/{g['id']}/revoke"), headers=H("bob")).status_code == 404
    listed = client.get(url(tid), headers=H("bob"))
    assert listed.status_code == (200 if can_list else 404)
    assert [x["status"] for x in grants(client, tid)] == ["active"]


def test_another_businesss_grant_is_not_found(team):
    client, _, _, tid = team
    other = client.post("/api/v1/identity/tenants", json={"name": "Bob Co"}, headers=H("bob")).json()["id"]
    theirs = give(client, other, by="bob").json()
    for gid in (theirs["id"], str(uuid.uuid4())):
        r = client.post(url(tid, f"/{gid}/revoke"), headers=H("alice"))
        assert r.status_code == 404
    assert grants(client, tid) == []
    assert [g["status"] for g in grants(client, other, by="bob")] == ["active"]


def test_a_reason_over_500_characters_is_refused(team):
    client, _, _, tid = team
    assert give(client, tid, reason="x" * 501).status_code == 422
    assert grants(client, tid) == []


SUPPORT = "sam-support"


def support_user(sub=SUPPORT, *, totp=True):
    [row] = owner_sql("select identity.dev_ensure_user(:s) as id", s=sub)
    owner_sql(
        "update identity.users set is_support = true, totp_enabled_at = case when :t then now() end where id = :u",
        u=row.id,
        t=totp,
    )
    return row.id


def support_grants(client, sub=SUPPORT):
    return client.get("/api/v1/support/grants", headers=H(sub))


def test_support_under_a_grant_cant_give_revoke_or_list_grants(team):
    client, _, _, tid = team
    support_user()
    g = give(client, tid).json()
    assert give(client, tid, by=SUPPORT).status_code == 404
    assert client.post(url(tid, f"/{g['id']}/revoke"), headers=H(SUPPORT)).status_code == 404
    assert client.get(url(tid), headers=H(SUPPORT)).status_code == 404
    assert [x["status"] for x in grants(client, tid)] == ["active"]
    assert "support.revoke" not in actions(tid)
    # Each request resolved as support under the grant (its view row was recorded first),
    # so the 404s are the permission refusing support, not an unresolved caller.
    views = owner_sql(
        "select support_grant_id, data->>'route_template' as route from platform.audit_log"
        " where business_id = :b and action = 'support.view' order by at, id",
        b=tid,
    )
    assert [(str(v.support_grant_id), v.route) for v in views] == [
        (g["id"], "/b/{business_id}/support-grants"),
        (g["id"], "/b/{business_id}/support-grants/{grant_id}/revoke"),
        (g["id"], "/b/{business_id}/support-grants"),
    ]


def test_support_lists_the_businesses_it_may_open_now(team):
    client, _, _, tid = team
    support_user()
    other = client.post("/api/v1/identity/tenants", json={"name": "Bob Co"}, headers=H("bob")).json()["id"]
    closed = client.post("/api/v1/identity/tenants", json={"name": "Carol Co"}, headers=H("carol")).json()["id"]
    assert support_grants(client).json() == {"grants": []}
    mine = give(client, tid).json()
    ended = give(client, other, by="bob").json()
    client.post(url(other, f"/{ended['id']}/revoke"), headers=H("bob"))
    give(client, closed, by="carol")
    owner_sql("update identity.businesses set status = 'closed' where id = :b", b=closed)
    r = support_grants(client)
    assert r.status_code == 200, r.text
    [listed] = r.json()["grants"]
    assert listed.pop("given_at") and listed.pop("given_by") == "alice@debug.invalid" and listed.pop("reason") is None
    assert listed == {
        "grant_id": mine["id"], "business_id": tid, "business_name": "Alice Co", "expires_at": mine["expires_at"],
        "sections": ["returns"],
    }
    owner_sql("update identity.support_grants set expires_at = now() - interval '1 second' where id = :g", g=mine["id"])
    assert support_grants(client).json() == {"grants": []}


@pytest.mark.parametrize("who", ["alice", "support-without-totp"])
def test_support_grants_is_not_found_for_anyone_else(team, who):
    client, _, _, tid = team
    if who != "alice":
        support_user(who, totp=False)
    give(client, tid)
    assert support_grants(client, who).status_code == 404


def test_my_businesses_marks_support_staff(team):  # the SPA asks GET /support/grants for them
    client, _, _, _ = team
    support_user()
    body = client.get("/api/v1/me/businesses", headers=H(SUPPORT)).json()
    # The switch values change by date (#715) and are tested in app/tests/test_help_features_postgres.py.
    assert set(body.pop("features")) == {"client_workspace", "live_invoices", "payments", "gstr2b", "signature", "bill_reader", "amazon_returns",
                                         "due_reminders", "data_export", "account_closure", "annual_return", "annual_files"}
    assert body == {"businesses": [], "is_support": True}
    assert client.get("/api/v1/me/businesses", headers=H("alice")).json()["is_support"] is False
