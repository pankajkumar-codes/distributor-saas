"""The two sign-up boxes and the Settings switch (issue #833) on PostgreSQL, through the API as app_rw.

Made-up data. Skipped unless PG_ADMIN_URL points at a disposable server.
"""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from platform_common.auth import set_local_verifier
from platform_common.fake_auth import CLIENT_ID, ISSUER

from ..service.consent import TERMS_VERSIONS, TERMS_WORDING, TIPS_SETTINGS, TIPS_SIGNUP, may_ask
from .auth_env import EMAIL, auth_env, one, sign_up, verify
from .conftest import PG_ADMIN_URL

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")


@pytest.fixture()
def env():
    with auth_env() as e:
        set_local_verifier(e[1].jwks(), issuer=ISSUER, client_id=CLIENT_ID)
        yield e
        set_local_verifier(None)


def rows(admin, email=EMAIL):
    with admin.connect() as c:
        return [tuple(r) for r in c.execute(text(
            "select c.kind, c.agreed, c.wording, c.version, c.source from identity.consents c"
            " join identity.users u on u.id = c.user_id where u.email = :e order by c.id"), {"e": email})]


def opted_in(admin, email=EMAIL):
    return one(admin, "select tips_opt_in from identity.users where email = :e", e=email)


@pytest.mark.parametrize("version", [None, "", "1999-01-01"])
def test_no_account_without_the_terms_and_the_code_still_works_after(env, version):
    client, _, mail, admin = env[:4]
    code = sign_up(client, mail).params["code"]
    r = verify(client, code, terms_version=version)
    assert (r.status_code, r.json()["error"]["code"], r.json()["error"]["field"]) == (422, "terms_required", "terms_version")
    assert one(admin, "select count(*) from identity.users") == 0
    assert verify(client, code).status_code == 200  # the refusal spent no try


@pytest.mark.parametrize("tips", [True, False])
def test_signup_stores_both_answers_with_the_words_shown(env, tips):
    client, _, mail, admin = env[:4]
    assert verify(client, sign_up(client, mail).params["code"], tips=tips).status_code == 200
    assert rows(admin) == [
        ("terms", True, TERMS_WORDING, TERMS_VERSIONS[-1], "signup"),
        ("tips", tips, TIPS_SIGNUP, None, "signup"),
    ]
    assert opted_in(admin) is tips


def test_tips_are_off_when_the_page_says_nothing(env):
    client, _, mail, admin = env[:4]
    assert verify(client, sign_up(client, mail).params["code"]).status_code == 200
    assert opted_in(admin) is False


def test_the_settings_switch_changes_only_the_caller_and_keeps_the_history(env):
    client, _, mail, admin = env[:4]
    ravi = "ravi@example.com"
    assert verify(client, sign_up(client, mail, email=ravi).params["code"], email=ravi).status_code == 200
    token = verify(client, sign_up(client, mail).params["code"]).json()["access_token"]
    me = {"Authorization": f"Bearer {token}"}
    get = lambda: client.get("/api/v1/me", headers=me).json()["user"]["tips"]  # noqa: E731
    put = lambda on: client.put("/api/v1/me/tips", headers=me, json={"on": on}).status_code  # noqa: E731
    assert get() is False
    assert [put(True), put(True)] == [204, 204]  # the second changes nothing and writes nothing
    assert (get(), opted_in(admin), opted_in(admin, ravi)) == (True, True, False)
    assert put(False) == 204
    assert (get(), opted_in(admin)) == (False, False)
    assert rows(admin)[2:] == [
        ("tips", True, TIPS_SETTINGS, None, "settings"),
        ("tips", False, TIPS_SETTINGS, None, "settings"),
    ]
    assert one(admin, "select string_agg(action, ',' order by id) from platform.audit_log where action like 'auth.tips_%'") \
        == "auth.tips_on,auth.tips_off"
    assert client.put("/api/v1/me/tips", json={"on": True}).status_code == 401


def test_company_accounts_cannot_turn_tips_on(env):
    client, _, mail, admin = env[:4]
    token = verify(client, sign_up(client, mail).params["code"]).json()["access_token"]
    with admin.begin() as c:
        c.execute(text("update identity.users set is_support = true where email = :e"), {"e": EMAIL})
    r = client.put("/api/v1/me/tips", headers={"Authorization": f"Bearer {token}"}, json={"on": True})
    assert r.status_code == 403, r.text
    with admin.connect() as c:  # nor does Home ask them (#839)
        c.execute(text("select set_config('app.user_id', id::text, false) from identity.users where email = :e"), {"e": EMAIL})
        assert may_ask(c) is False
    assert opted_in(admin) is False


def test_the_history_cannot_be_changed_or_written_for_someone_else(env):
    client, _, mail, admin = env[:4]
    assert verify(client, sign_up(client, mail).params["code"], tips=True).status_code == 200
    me = one(admin, "select id from identity.users where email = :e", e=EMAIL)
    add = ("insert into identity.consents (id, user_id, kind, agreed, wording, source)"
           " values (gen_random_uuid(), :u, 'tips', true, 'x', 'settings')")
    tries = [("update identity.consents set agreed = false", {}), ("delete from identity.consents", {}), (add, {"u": me})]
    for sql, params in tries:
        with admin.connect() as c, pytest.raises(DBAPIError):
            c.execute(text("set role app_rw"))
            c.execute(text("select set_config('app.user_id', '00000000-0000-0000-0000-000000000001', false)"))
            c.execute(text(sql), params)
    assert len(rows(admin)) == 2


def test_deleting_the_login_turns_tips_off_and_keeps_the_proof(env):
    client, _, mail, admin = env[:4]
    assert verify(client, sign_up(client, mail).params["code"], tips=True).status_code == 200
    with admin.begin() as c:
        c.execute(text("update identity.users set cognito_sub = 'deleted:' || id, email = 'gone@deleted.invalid'"))
    assert opted_in(admin, "gone@deleted.invalid") is False
    assert len(rows(admin, "gone@deleted.invalid")) == 2
