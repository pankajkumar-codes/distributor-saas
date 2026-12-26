"""Recording for the team's metrics dashboards: where a sign-up came from (once, at sign-up), which days a customer
used Kartaa, and how many sign-up codes went out each day. On PostgreSQL, as app_rw.

Skipped unless PG_ADMIN_URL points at a disposable server.
"""

from http.cookies import SimpleCookie

import pytest
from sqlalchemy import create_engine, exc, text

from platform_common.auth import set_local_verifier
from platform_common.fake_auth import CLIENT_ID, ISSUER

from app.modules.identity.service.consent import TERMS_VERSIONS

from .auth_env import ORIGIN, PASSWORD, auth_env, one, sign_up
from .conftest import PG_ADMIN_URL

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")

ANDROID = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36"
)


@pytest.fixture()
def env():
    with auth_env() as (client, idp, mail, admin):
        set_local_verifier(idp.jwks(), issuer=ISSUER, client_id=CLIENT_ID)
        yield client, idp, mail, admin
        set_local_verifier(None)


def join(client, mail, email, came_from=None):
    code = sign_up(client, mail, email).params["code"]
    body = {"email": email, "code": code, "password": PASSWORD, "terms_version": TERMS_VERSIONS[-1]}
    if came_from is not None:
        body["came_from"] = came_from
    done = client.post("/api/v1/auth/signup/verify", json=body, headers=ORIGIN)
    assert done.status_code == 200, done.text
    return SimpleCookie(done.headers["set-cookie"])["__Secure-rt"].value


def sources(admin):
    with admin.connect() as c:
        return sorted(
            tuple(r)
            for r in c.execute(
                text(
                    "select u.email, s.source, s.medium, s.campaign, s.referrer, s.start"
                    " from identity.signup_sources s join identity.users u on u.id = s.user_id"
                )
            )
        )


def days(admin):
    with admin.connect() as c:
        return sorted(
            tuple(r)
            for r in c.execute(
                text(
                    "select u.email, d.day is not null"
                    " from identity.usage_days d join identity.users u on u.id = d.user_id"
                )
            )
        )


def refresh(client, rt):
    return client.post("/api/v1/auth/refresh", headers={**ORIGIN, "cookie": f"__Secure-rt={rt}", "user-agent": ANDROID})


def test_sign_up_keeps_where_the_person_came_from_as_short_tags(env):
    client, idp, mail, admin = env
    join(
        client,
        mail,
        "asha@example.com",
        {
            "source": "Google",
            "medium": "CPC",
            "campaign": "Diwali Sale",
            "referrer": "https://www.google.com/search?q=gst",
            "start": "invoices",
        },
    )
    join(
        client,
        mail,
        "bala@example.com",
        {"source": "<b>bad</b>", "referrer": "https://www.kartaa.co.in/", "start": "x"},
    )
    join(client, mail, "chitra@example.com", {})  # came straight to the page: a row with nothing in it
    join(client, mail, "dev@example.com")  # an older app that sends nothing: no row
    assert sources(admin) == [
        ("asha@example.com", "google", "cpc", "diwali-sale", "google.com", "invoices"),
        ("bala@example.com", None, None, None, None, None),
        ("chitra@example.com", None, None, None, None, None),
    ]


def test_codes_sent_are_counted_per_day_without_naming_anyone(env):
    client, idp, mail, admin = env
    sign_up(client, mail, "asha@example.com")
    sign_up(client, mail, "bala@example.com")
    assert one(admin, "select n from identity.signup_steps where step = 'code_sent'") == 2
    cols = {
        r[0]
        for r in admin.connect().execute(
            text(
                "select column_name from information_schema.columns where table_schema = 'identity' and table_name = 'signup_steps'"
            )
        )
    }
    assert cols == {"day", "step", "n"}


def test_a_foreground_refresh_notes_the_day_once(env):
    client, idp, mail, admin = env
    rt = join(client, mail, "asha@example.com", {})
    for _ in range(3):
        assert refresh(client, rt).status_code == 200
    assert days(admin) == [("asha@example.com", True)]


def test_app_rw_cannot_read_the_rows_or_write_for_someone_else(env):
    client, idp, mail, admin = env
    rt = join(client, mail, "asha@example.com", {"source": "google"})
    refresh(client, rt)
    svc = create_engine(admin.url.set(username="app_rw", password="local-only"))
    for table in ("signup_sources", "usage_days", "signup_steps"):
        with svc.connect() as c:
            with pytest.raises(exc.ProgrammingError):
                c.execute(text(f"select * from identity.{table}")).all()
    with svc.connect() as c:
        # Not bound to a newly made user: nothing is written, and the existing row is not changed.
        c.execute(text("select identity.auth_note_signup_source('evil', null, null, null, null)"))
        uid = c.execute(text("select identity.auth_user_by_email('asha@example.com')")).scalar()
        c.execute(
            text("select set_config('app.user_id', :u, true), set_config('app.user_sub', 'wrong', true)"),
            {"u": str(uid)},
        )
        c.execute(text("select identity.auth_note_signup_source('evil', null, null, null, null)"))
        c.commit()
    svc.dispose()
    assert sources(admin) == [("asha@example.com", "google", None, None, None, None)]


def test_deleting_the_login_removes_its_source_and_days(env):
    client, idp, mail, admin = env
    rt = join(client, mail, "asha@example.com", {"source": "google"})
    join(client, mail, "bala@example.com", {"source": "whatsapp"})
    refresh(client, rt)
    with admin.begin() as c:
        c.execute(
            text("update identity.users set cognito_sub = 'deleted:' || id::text where email = 'asha@example.com'")
        )
    assert sources(admin) == [("bala@example.com", "whatsapp", None, None, None, None)]
    assert days(admin) == []


def test_a_failure_while_noting_the_source_never_fails_the_sign_up(env, monkeypatch, caplog):
    client, idp, mail, admin = env
    from app.modules.identity.service import came_from

    monkeypatch.setattr(came_from, "clean", lambda *a: came_from.CameFrom(source="UPPER CASE"))  # the CHECK refuses it
    join(client, mail, "asha@example.com", {"source": "x"})
    assert "note_signup_source failed" in caplog.text
    assert sources(admin) == []
    assert one(admin, "select count(*) from identity.users where email = 'asha@example.com'") == 1


def test_the_day_and_month_come_from_the_api_clock_not_the_database(env, monkeypatch):
    client, idp, mail, admin = env
    from datetime import datetime, timedelta, timezone

    from platform_common.clock import FrozenClock, get_clock

    from app.api import app

    # Half past midnight in India is still 31 December in UTC: the India date must win.
    ist = timezone(timedelta(hours=5, minutes=30))
    app.dependency_overrides[get_clock] = lambda: FrozenClock(datetime(2027, 1, 1, 0, 30, tzinfo=ist))
    try:
        rt = join(client, mail, "asha@example.com", {})
        assert refresh(client, rt).status_code == 200
    finally:
        app.dependency_overrides.pop(get_clock, None)
    assert one(admin, "select day::text from identity.usage_days") == "2027-01-01"
    assert one(admin, "select month::text from identity.usage_months") == "2027-01-01"
    assert one(admin, "select day::text from identity.signup_steps") == "2027-01-01"
