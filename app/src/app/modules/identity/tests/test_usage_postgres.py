"""How customers open Kartaa (#808, D-184): a foreground refresh notes (month, way, device) once per month. On
PostgreSQL, as app_rw. Reading counts comes with the owner-only page, in its own change.

Skipped unless PG_ADMIN_URL points at a disposable server.
"""

from http.cookies import SimpleCookie

import pytest
from sqlalchemy import text

from platform_common.auth import set_local_verifier
from platform_common.fake_auth import CLIENT_ID, ISSUER

from .auth_env import ORIGIN, auth_env, one, sign_up, verify
from .conftest import PG_ADMIN_URL

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")

ANDROID = "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"
WINDOWS = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def account(client, mail, idp, email, *, totp=False):
    done = verify(client, sign_up(client, mail, email).params["code"], email=email)
    assert done.status_code == 200, done.text
    bearer = {"authorization": f"Bearer {done.json()['access_token']}"}
    rt = SimpleCookie(done.headers["set-cookie"])["__Secure-rt"].value
    if totp:
        secret = client.post("/api/v1/me/totp/setup", headers=bearer).json()["secret"]
        assert client.post("/api/v1/me/totp/confirm", json={"code": idp.totp_code(secret)}, headers=bearer).status_code == 204
    return bearer, rt


def refresh(client, rt, ua, via=None, background=False):
    headers = {**ORIGIN, "cookie": f"__Secure-rt={rt}", "user-agent": ua}
    if background:
        headers["x-background"] = "1"
    return client.post("/api/v1/auth/refresh", params={"via": via} if via else {}, headers=headers)


def rows(admin):
    with admin.connect() as c:
        return sorted(
            tuple(r)
            for r in c.execute(
                text(
                    "select u.email, x.channel, x.os from identity.usage_months x join identity.users u on u.id = x.user_id"
                )
            )
        )


@pytest.fixture()
def env():
    with auth_env() as (client, idp, mail, admin):
        set_local_verifier(idp.jwks(), issuer=ISSUER, client_id=CLIENT_ID)
        yield client, idp, mail, admin
        set_local_verifier(None)


def test_a_foreground_refresh_notes_way_and_device_once_per_month(env):
    client, idp, mail, admin = env
    _, rt = account(client, mail, idp, "asha@example.com")
    for _ in range(3):
        assert refresh(client, rt, ANDROID).status_code == 200
    assert refresh(client, rt, ANDROID, via="installed").status_code == 200
    assert refresh(client, rt, WINDOWS).status_code == 200
    assert rows(admin) == [
        ("asha@example.com", "computer_browser", "windows"),
        ("asha@example.com", "installed", "android"),
        ("asha@example.com", "phone_browser", "android"),
    ]
    assert one(admin, "select count(*) from identity.usage_months where month = date_trunc('month', now() at time zone 'Asia/Kolkata')::date") == 3


def test_background_polls_and_refused_refreshes_note_nothing(env):
    client, idp, mail, admin = env
    _, rt = account(client, mail, idp, "asha@example.com")
    assert refresh(client, rt, IPHONE, background=True).status_code == 200
    assert rows(admin) == []
    with admin.begin() as c:
        c.execute(text("update identity.sessions set revoked_at = now(), revoke_reason = 'signout'"))
    assert refresh(client, rt, IPHONE).status_code == 401
    assert rows(admin) == []


def test_an_unknown_way_counts_as_a_browser_and_no_user_agent_is_stored(env):
    client, idp, mail, admin = env
    _, rt = account(client, mail, idp, "asha@example.com")
    assert refresh(client, rt, IPHONE, via="something-else").status_code == 200
    assert rows(admin) == [("asha@example.com", "phone_browser", "ios")]
    cols = {
        r[0]
        for r in admin.connect().execute(
            text("select column_name from information_schema.columns where table_schema = 'identity' and table_name = 'usage_months'")
        )
    }
    assert cols == {"month", "user_id", "channel", "os"}


def test_app_rw_cannot_read_or_write_the_rows_directly(env):
    client, idp, mail, admin = env
    _, rt = account(client, mail, idp, "asha@example.com")
    refresh(client, rt, ANDROID)
    from sqlalchemy import create_engine, exc

    svc = create_engine(admin.url.set(username="app_rw", password="local-only"))
    with svc.connect() as c:
        with pytest.raises(exc.ProgrammingError):
            c.execute(text("select * from identity.usage_months")).all()
    with svc.connect() as c:
        # A direct call with someone's sub but no live session key writes nothing.
        c.execute(text("select identity.auth_note_usage('sid', 'nope', 'x', 'installed', 'android')"))
        c.commit()
    svc.dispose()
    assert rows(admin) == [("asha@example.com", "phone_browser", "android")]


def test_deleting_the_login_removes_its_rows_and_old_months_are_pruned(env):
    client, idp, mail, admin = env
    _, a = account(client, mail, idp, "asha@example.com")
    _, b = account(client, mail, idp, "bala@example.com")
    refresh(client, a, ANDROID)
    with admin.begin() as c:
        c.execute(
            text(
                "insert into identity.usage_months (month, user_id, channel, os)"
                " select (date_trunc('month', now() at time zone 'Asia/Kolkata') - interval '25 months')::date, id, 'installed', 'ios'"
                " from identity.users where email = 'bala@example.com'"
            )
        )
        c.execute(text("update identity.users set cognito_sub = 'deleted:' || id::text where email = 'asha@example.com'"))
    assert rows(admin) == [("bala@example.com", "installed", "ios")]
    refresh(client, b, WINDOWS)  # a new row prunes months older than 24
    assert rows(admin) == [("bala@example.com", "computer_browser", "windows")]


def test_a_failure_while_noting_usage_never_fails_the_refresh(env, monkeypatch, caplog):
    client, idp, mail, admin = env
    _, rt = account(client, mail, idp, "asha@example.com")
    from app.modules.identity.service import usage

    monkeypatch.setattr(usage, "groups", lambda via, ua: ("not_a_channel", "android"))  # the table's CHECK refuses it
    r = refresh(client, rt, ANDROID)
    assert r.status_code == 200, r.text
    assert r.json()["access_token"]
    assert "note_usage failed" in caplog.text
    assert rows(admin) == []
    # The session itself was still touched and stays usable.
    monkeypatch.undo()
    assert refresh(client, rt, ANDROID).status_code == 200
    assert rows(admin) == [("asha@example.com", "phone_browser", "android")]
