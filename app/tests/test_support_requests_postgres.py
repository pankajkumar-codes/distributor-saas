"""Support requests inside Kartaa (issue #812, docs/SUPPORT_REQUESTS.md): the customer raises one from the Help page,
sees its status and the reply; the internal team answers through /support/requests.

Made-up data. Skipped unless PG_ADMIN_URL points at a disposable server.
"""

import uuid

import pytest
from sqlalchemy import text

from app.modules.filing.tests.conftest import PG_ADMIN_URL, as_user, new_business, seed_member
from app.modules.identity import support_requests
from platform_common.mail_templates import SUPPORT_EMAIL
from platform_common.mailer import FakeMailer

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")

SAM = "sam-support"


@pytest.fixture()
def mail(monkeypatch):
    m = FakeMailer()
    monkeypatch.setattr(support_requests, "mailer", lambda: m)
    return m


def H(sub: str, key: bool = False) -> dict:
    return {**as_user(sub), **({"Idempotency-Key": uuid.uuid4().hex} if key else {})}


def base(b) -> str:
    return f"/api/v1/b/{b}/support/requests"


def raise_one(pg, b, sub="alice", subject="Invoice will not finalise", key=None, **over):
    body = {"category": "invoices", "category_label": "Creating or sending an invoice", "subject": subject,
            "message": "The Finalise button shows an error.", **over}
    return pg.client.post(base(b), json=body, headers={**as_user(sub), "Idempotency-Key": key or uuid.uuid4().hex})


def staff(pg, sub=SAM, totp=True):
    with pg.owner.connect() as c:
        uid = c.execute(text("select identity.dev_ensure_user(:s)"), {"s": sub}).scalar()
        c.execute(text("update identity.users set is_support = true,"
                       " totp_enabled_at = case when :t then now() end where id = :u"), {"u": uid, "t": totp})
    return uid


def test_raise_list_read_reply_and_close(pg, mail):
    b = new_business(pg, "alice")
    r = raise_one(pg, b)
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["request"]["status"] == "open" and t["request"]["mine"] is True
    assert t["request"]["category_label"] == "Creating or sending an invoice"
    assert [(m["author"], m["mine"]) for m in t["messages"]] == [("customer", True)]
    rid = t["request"]["id"]
    [(tmpl, to, params)] = mail.sent
    assert (tmpl, to) == ("support_request_new_support", SUPPORT_EMAIL)
    assert params["request_id"] == rid and params["subject"] == "Invoice will not finalise"

    listed = pg.client.get(base(b), headers=H("alice")).json()["requests"]
    assert [x["id"] for x in listed] == [rid]
    assert pg.client.get(base(b) + "?status=closed", headers=H("alice")).json()["requests"] == []

    closed = pg.client.post(f"{base(b)}/{rid}/close", headers=H("alice")).json()
    assert closed["request"]["status"] == "closed" and closed["request"]["closed_at"]
    again = pg.client.post(f"{base(b)}/{rid}/messages", json={"message": "Still broken"}, headers=H("alice", True))
    assert again.status_code == 200, again.text
    assert again.json()["request"]["status"] == "open" and again.json()["request"]["closed_at"] is None
    assert len(again.json()["messages"]) == 2
    assert mail.sent[-1][0] == "support_request_reply_support"


def test_the_same_idempotency_key_raises_one_request(pg, mail):
    b = new_business(pg, "alice")
    key = uuid.uuid4().hex
    first, second = raise_one(pg, b, key=key), raise_one(pg, b, key=key)
    assert first.status_code == 201 and second.status_code == 201
    assert first.json()["request"]["id"] == second.json()["request"]["id"]
    assert len(pg.client.get(base(b), headers=H("alice")).json()["requests"]) == 1
    assert len(mail.sent) == 1
    assert raise_one(pg, b, key=key, subject="Different").status_code == 409


def test_owner_sees_every_request_billing_sees_only_their_own(pg, mail):
    b = new_business(pg, "alice")
    seed_member(pg, b, "bill", "billing")
    seed_member(pg, b, "carl", "billing")
    mine = raise_one(pg, b, "bill").json()["request"]["id"]
    theirs = raise_one(pg, b, "carl").json()["request"]["id"]
    owner_view = pg.client.get(base(b), headers=H("alice")).json()["requests"]
    assert {x["id"] for x in owner_view} == {mine, theirs} and not any(x["mine"] for x in owner_view)
    assert [x["id"] for x in pg.client.get(base(b), headers=H("bill")).json()["requests"]] == [mine]
    assert pg.client.get(f"{base(b)}/{theirs}", headers=H("bill")).status_code == 404
    assert pg.client.post(f"{base(b)}/{theirs}/close", headers=H("bill")).status_code == 404
    assert pg.client.get(f"{base(b)}/{theirs}", headers=H("alice")).status_code == 200


def test_another_business_cannot_see_or_touch_a_request(pg, mail):
    a = new_business(pg, "alice")
    other = new_business(pg, "bob")
    rid = raise_one(pg, a).json()["request"]["id"]
    assert pg.client.get(f"{base(other)}/{rid}", headers=H("bob")).status_code == 404
    assert pg.client.post(f"{base(other)}/{rid}/messages", json={"message": "x"},
                          headers=H("bob", True)).status_code == 404
    assert pg.client.get(base(other), headers=H("bob")).json()["requests"] == []
    # naming the other business in the path is refused before any request is read
    assert pg.client.get(f"{base(a)}/{rid}", headers=H("bob")).status_code == 404
    assert pg.client.get(base(a), headers=H("bob")).status_code == 404


def test_support_viewing_under_a_grant_sees_no_requests(pg, mail):
    b = new_business(pg, "alice")
    raise_one(pg, b)
    staff(pg)
    r = pg.client.post(f"/api/v1/b/{b}/support-grants", json={"sections": ["customers"]}, headers=H("alice"))
    assert r.status_code in (200, 201), r.text
    assert pg.client.get(base(b), headers=H(SAM)).status_code == 404
    assert raise_one(pg, b, SAM).status_code == 404


def test_bad_input_is_refused(pg, mail):
    b = new_business(pg, "alice")
    assert raise_one(pg, b, category="Not A Code").status_code == 422
    for code in ("café", "ınvoices", "_x", "x"):  # non-ASCII lowercase letters too: the database check takes a-z only
        assert raise_one(pg, b, category=code).status_code == 422, code
    assert raise_one(pg, b, subject="   ").status_code == 422
    assert raise_one(pg, b, message="x" * 4001).status_code == 422
    assert pg.client.get(base(b) + "?status=pending", headers=H("alice")).status_code == 422
    assert pg.client.get(f"{base(b)}/not-an-id", headers=H("alice")).status_code == 404
    assert mail.sent == []


def test_a_day_has_a_cap_on_new_requests(pg, mail, monkeypatch):
    monkeypatch.setattr(support_requests, "REQUESTS_PER_DAY", 2)
    b = new_business(pg, "alice")
    assert raise_one(pg, b).status_code == 201
    assert raise_one(pg, b).status_code == 201
    r = raise_one(pg, b)
    assert r.status_code == 409 and r.json()["error"]["code"] == "too_many_requests"


def test_staff_inbox_reply_and_status(pg, mail):
    b = new_business(pg, "alice")
    rid = raise_one(pg, b).json()["request"]["id"]
    staff(pg)
    inbox = pg.client.get("/api/v1/support/requests", headers=H(SAM))
    assert inbox.status_code == 200, inbox.text
    [row] = inbox.json()["requests"]
    assert row["id"] == rid and row["business_id"] == str(b) and row["status"] == "open"
    assert row["business_name"] == "Test Traders"  # its own name, not "A business" (#822)

    detail = pg.client.get(f"/api/v1/support/requests/{rid}", headers=H(SAM)).json()
    assert detail["request"]["requester_email"] and detail["request"]["business_name"] == "Test Traders"
    mid = str(uuid.uuid4())
    for _ in range(2):  # the same message id twice adds one message
        r = pg.client.post(f"/api/v1/support/requests/{rid}/messages",
                           json={"message_id": mid, "message": "Fixed now, please try again."}, headers=H(SAM))
        assert r.status_code == 200, r.text
    assert r.json()["request"]["status"] == "answered"
    assert [m["author"] for m in r.json()["messages"]] == ["customer", "staff"]
    answered = [p for t, to, p in mail.sent if t == "support_request_answered"]
    assert len(answered) == 1, "a retried reply sends no second email"
    assert answered[0]["business_name"] == "Test Traders"
    assert answered[0]["link"].endswith(f"/b/{b}/help/requests/{rid}")
    other = raise_one(pg, b, subject="Another").json()["request"]["id"]
    taken = pg.client.post(f"/api/v1/support/requests/{other}/messages", json={"message_id": mid, "message": "x"},
                           headers=H(SAM))
    assert taken.status_code == 409 and taken.json()["error"]["code"] == "message_id_taken"

    seen = pg.client.get(f"{base(b)}/{rid}", headers=H("alice")).json()
    assert seen["request"]["status"] == "answered" and seen["request"]["last_author"] == "staff"
    assert seen["messages"][1] == {**seen["messages"][1], "author": "staff", "mine": False}

    s = pg.client.post(f"/api/v1/support/requests/{rid}/status", json={"status": "closed"}, headers=H(SAM))
    assert s.status_code == 200 and s.json()["request"]["status"] == "closed"
    again = pg.client.post(f"/api/v1/support/requests/{rid}/status", json={"status": "closed"}, headers=H(SAM))
    assert again.status_code == 200
    with pg.owner.connect() as c:  # who did what, once each, on the staff member's own log and without the text (OQ-SR-4)
        rows = c.execute(text("select action, business_id, data from platform.audit_log a join identity.users u on u.id = a.user_id"
                              " where u.cognito_sub = :s and target_id = :r and action like 'staff.%' order by at, a.id"),
                         {"s": SAM, "r": rid}).all()
    assert [tuple(r) for r in rows] == [("staff.request_replied", None, {"message_id": mid}),
                                        ("staff.request_status_changed", None, {"from": "answered", "to": "closed"})]


def test_staff_routes_are_hidden_from_everyone_else(pg, mail):
    b = new_business(pg, "alice")
    rid = raise_one(pg, b).json()["request"]["id"]
    staff(pg, "sam-no-totp", totp=False)
    for sub in ("alice", "sam-no-totp"):
        assert pg.client.get("/api/v1/support/requests", headers=H(sub)).status_code == 404
        assert pg.client.get(f"/api/v1/support/requests/{rid}", headers=H(sub)).status_code == 404
        r = pg.client.post(f"/api/v1/support/requests/{rid}/messages",
                           json={"message_id": str(uuid.uuid4()), "message": "x"}, headers=H(sub))
        assert r.status_code == 404
    staff(pg)
    assert pg.client.get(f"/api/v1/support/requests/{uuid.uuid4()}", headers=H(SAM)).status_code == 404


def test_the_app_role_cannot_forge_a_team_reply_or_rewrite_a_request(pg, mail):
    """Row-level security and column grants: even a bug in the customer routes can't write a team reply, write as
    another member, or change what the customer wrote."""
    a = new_business(pg, "alice")
    rid = raise_one(pg, a).json()["request"]["id"]
    with pg.owner.connect() as c:
        alice = c.execute(text("select id from identity.users where cognito_sub = 'alice'")).scalar()

    def attempt(sql, **params):
        with pg.app_rw.connect() as c, c.begin():
            c.execute(text("select set_config('app.tenant_id', :t, true), set_config('app.user_id', :u, true)"),
                      {"t": str(a), "u": str(alice)})
            c.execute(text(sql), params)

    insert = ("insert into identity.support_request_messages (id, request_id, business_id, author, author_user_id,"
              " body) values (gen_random_uuid(), :r, :b, :who, :u, 'x')")
    attempt(insert, r=rid, b=a, who="customer", u=alice)  # the row the app itself writes
    for who, u in (("staff", alice), ("customer", uuid.uuid4())):
        with pytest.raises(Exception):
            attempt(insert, r=rid, b=a, who=who, u=u)
    for sql in ("update identity.support_requests set subject = 'x' where id = :r",
                "update identity.support_request_messages set body = 'x' where request_id = :r",
                "delete from identity.support_request_messages where request_id = :r"):
        with pytest.raises(Exception):
            attempt(sql, r=rid)


def test_after_delete_my_login_the_request_stays_and_no_mail_goes_to_the_placeholder(pg, mail):
    b = new_business(pg, "alice")
    seed_member(pg, b, "bill", "billing")
    rid = raise_one(pg, b, "bill").json()["request"]["id"]
    with pg.owner.connect() as c:  # what auth_delete_my_login leaves on the user row
        c.execute(text("update identity.users set email = 'deleted-' || id || '@deleted.invalid', name = null"
                       " where cognito_sub = 'bill'"))
    staff(pg)
    r = pg.client.post(f"/api/v1/support/requests/{rid}/messages",
                       json={"message_id": str(uuid.uuid4()), "message": "Answered."}, headers=H(SAM))
    assert r.status_code == 200, r.text
    assert [t for t, _, _ in mail.sent if t == "support_request_answered"] == []
    assert [x["id"] for x in pg.client.get(base(b), headers=H("alice")).json()["requests"]] == [rid]


def test_reopen_a_solved_request(pg, mail):
    """Issue #844: Reopen beside the Solved banner. Owners reopen any request of the business, others their own."""
    b = new_business(pg, "alice")
    seed_member(pg, b, "bill", "billing")
    seed_member(pg, b, "carl", "billing")
    rid = raise_one(pg, b, "bill").json()["request"]["id"]
    still_open = pg.client.post(f"{base(b)}/{rid}/reopen", headers=H("bill"))
    assert still_open.status_code == 200 and still_open.json()["request"]["status"] == "open"
    pg.client.post(f"{base(b)}/{rid}/close", headers=H("bill"))
    assert pg.client.post(f"{base(b)}/{rid}/reopen", headers=H("carl")).status_code == 404
    other = new_business(pg, "bob")
    assert pg.client.post(f"{base(other)}/{rid}/reopen", headers=H("bob")).status_code == 404
    for sub in ("alice", "alice"):  # the owner may, and again is no change
        r = pg.client.post(f"{base(b)}/{rid}/reopen", headers=H(sub))
        assert r.status_code == 200, r.text
        assert r.json()["request"]["status"] == "open" and r.json()["request"]["closed_at"] is None
    assert len(r.json()["messages"]) == 1
    staff(pg)
    inbox = pg.client.get("/api/v1/support/requests?status=open", headers=H(SAM)).json()["requests"]
    assert [x["id"] for x in inbox] == [rid]
