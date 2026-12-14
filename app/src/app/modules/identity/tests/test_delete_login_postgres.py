"""POST /me/delete-login on PostgreSQL (issue #699 part 4, docs/ACCOUNT_CLOSURE.md): a team member deletes their own
login; an owner of an open business can't; the typed email, the fresh sign-in and the switches are checked.

Made-up data. Skipped unless PG_ADMIN_URL points at a disposable server.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from platform_common.auth import set_local_verifier
from platform_common.clock import FrozenClock, get_clock
from platform_common.fake_auth import CLIENT_ID, ISSUER

from .auth_env import EMAIL, auth_env, one, sign_up, verify
from .conftest import PG_ADMIN_URL

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")

SWITCHES = ("account.data_export.enabled", "account.closure.enabled")


def _switches(admin, on: bool, keys=SWITCHES):
    with admin.begin() as c:
        for key in keys:
            c.execute(text("update refdata.values set value = :v where key = :k"),
                      {"v": "true" if on else "false", "k": key})
        c.execute(text("insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)"
                       " values (:i, 'test', '{}', 0, 0, 1)"), {"i": uuid.uuid4()})


@pytest.fixture()
def env():
    with auth_env() as e:
        _switches(e[3], True)
        set_local_verifier(e[1].jwks(), issuer=ISSUER, client_id=CLIENT_ID)
        yield e
        set_local_verifier(None)


def _signed_in(client, mail):
    r = verify(client, sign_up(client, mail).params["code"])
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def _business(admin, role: str, status: str = "active") -> uuid.UUID:
    """A business someone else owns, with the caller as `role` (or the caller's own, for role owner)."""
    b = uuid.uuid4()
    with admin.begin() as c:
        me, sub = c.execute(text("select id, cognito_sub from identity.users where email = :e"), {"e": EMAIL}).one()
        owner = me if role == "owner" else c.execute(text(
            "insert into identity.users (id, cognito_sub, email) values (gen_random_uuid(), :s, :e) returning id"
        ), {"s": f"sub-{b}", "e": f"owner-{b.hex[:8]}@example.com"}).scalar_one()
        c.execute(text("insert into identity.businesses (id, name, status, created_by) values (:b, 'Test Traders', :s, :o)"),
                  {"b": b, "s": status, "o": owner})
        c.execute(text("insert into identity.memberships (id, business_id, user_id, user_sub, role, email)"
                       " values (gen_random_uuid(), :b, :o, :osub, 'owner', 'owner@example.com')"),
                  {"b": b, "o": owner, "osub": sub if role == "owner" else f"sub-{b}"})
        if role != "owner":
            c.execute(text("insert into identity.memberships (id, business_id, user_id, user_sub, role, email,"
                           " display_name) values (gen_random_uuid(), :b, :u, :s, :r, :e, 'Asha')"),
                      {"b": b, "u": me, "s": sub, "r": role, "e": EMAIL})
    return b


def _delete(client, access, email=EMAIL):
    return client.post("/api/v1/me/delete-login", json={"confirm_email": email},
                       headers={"authorization": f"Bearer {access}"})


def test_a_team_member_deletes_their_login(env):
    client, idp, mail, admin = env
    access = _signed_in(client, mail)
    biz = _business(admin, "admin")
    user_id, sub = one(admin, "select id from identity.users where email = :e", e=EMAIL), \
        one(admin, "select cognito_sub from identity.users where email = :e", e=EMAIL)
    assert idp.user(EMAIL).sub == sub

    r = _delete(client, access, email="  ASHA@example.com ")
    assert r.status_code == 204, r.text
    assert "Max-Age=0" in r.headers["set-cookie"]

    with admin.connect() as c:
        u = c.execute(text("select email, name, cognito_sub, totp_enabled_at, due_reminders_off from identity.users"
                           " where id = :u"), {"u": user_id}).one()
        assert u.email == f"deleted-{user_id}@deleted.invalid" and u.name is None
        assert u.cognito_sub == f"deleted:{user_id}" and u.totp_enabled_at is None and u.due_reminders_off
        m = c.execute(text("select status, email, display_name, user_sub, deactivation_reason from identity.memberships"
                           " where business_id = :b and user_id = :u"), {"b": biz, "u": user_id}).one()
        assert tuple(m) == ("deactivated", None, None, None, "login deleted")
        assert c.execute(text("select count(*) from identity.sessions where user_id = :u and revoked_at is null"),
                         {"u": user_id}).scalar() == 0
        assert c.execute(text("select count(*) from identity.memberships where business_id = :b and role = 'owner'"
                              " and status = 'active'"), {"b": biz}).scalar() == 1  # the owner is untouched
        audit = c.execute(text("select action, business_id from platform.audit_log where user_id = :u"
                               " and action = 'auth.login_deleted'"), {"u": user_id}).all()
        assert [(a.action, a.business_id) for a in audit] == [("auth.login_deleted", None)]

    assert idp.user(EMAIL) is None
    assert mail.sent[-1][:2] == ("login_deleted", EMAIL)
    assert client.get("/api/v1/me/businesses", headers={"authorization": f"Bearer {access}"}).status_code == 401
    r = client.post("/api/v1/auth/signin", json={"email": EMAIL, "password": "Correct-Horse-42!"})
    assert r.status_code in (400, 401), r.text


@pytest.mark.parametrize("status", ["active", "closing"])
def test_an_owner_of_an_open_business_is_refused(env, status):
    client, idp, mail, admin = env
    access = _signed_in(client, mail)
    _business(admin, "owner", status)
    r = _delete(client, access)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "owns_business"), r.text
    assert one(admin, "select email from identity.users where email = :e", e=EMAIL) == EMAIL
    assert one(admin, "select count(*) from identity.sessions where revoked_at is null") == 1
    assert idp.user(EMAIL) is not None


def test_an_owner_of_a_closed_business_may_delete(env):
    client, idp, mail, admin = env
    access = _signed_in(client, mail)
    _business(admin, "owner", "closed")
    assert _delete(client, access).status_code == 204


def test_the_typed_email_must_match(env):
    client, idp, mail, admin = env
    access = _signed_in(client, mail)
    r = _delete(client, access, email="someone@example.com")
    assert (r.status_code, r.json()["error"]["code"]) == (422, "email_mismatch"), r.text
    assert one(admin, "select email from identity.users where email = :e", e=EMAIL) == EMAIL


def test_an_old_sign_in_must_sign_in_again(env):
    client, idp, mail, admin = env
    access = _signed_in(client, mail)
    from app import api as app_api

    app_api.app.dependency_overrides[get_clock] = lambda: FrozenClock(datetime.now(UTC) + timedelta(hours=1))
    r = _delete(client, access)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "reauth_required"), r.text
    assert one(admin, "select email from identity.users where email = :e", e=EMAIL) == EMAIL


def test_a_provider_failure_keeps_everything(env, monkeypatch):
    client, idp, mail, admin = env
    access = _signed_in(client, mail)

    def boom(sub):
        raise RuntimeError("provider down")

    monkeypatch.setattr(idp, "delete_user", boom)
    assert _delete(client, access).status_code == 500
    assert one(admin, "select email from identity.users where email = :e", e=EMAIL) == EMAIL
    assert one(admin, "select count(*) from identity.sessions where revoked_at is null") == 1
    assert one(admin, "select count(*) from platform.audit_log where action = 'auth.login_deleted'") == 0


@pytest.mark.parametrize("keys", [SWITCHES[:1], SWITCHES[1:]])
def test_the_route_is_a_404_while_a_switch_is_off(env, keys):
    client, idp, mail, admin = env
    access = _signed_in(client, mail)
    _switches(admin, False, keys)
    assert _delete(client, access).status_code == 404
    assert one(admin, "select email from identity.users where email = :e", e=EMAIL) == EMAIL
