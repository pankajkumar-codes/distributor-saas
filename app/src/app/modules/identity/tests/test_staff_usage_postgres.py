"""How customers open Kartaa on the team area's Customers page (#825, D-184, D-187): GET /staff/usage on PostgreSQL as
app_rw. Counts only, for roles that cover 'numbers'. Skipped unless PG_ADMIN_URL points at a disposable server."""

from http.cookies import SimpleCookie

import pytest
from sqlalchemy import text

from .auth_env import ORIGIN, sign_up, verify
from .conftest import PG_ADMIN_URL
from .test_staff_postgres import API, ASHA, env, hire  # noqa: F401  (env is a fixture)
from .test_usage_postgres import ANDROID, IPHONE, WINDOWS

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")

USAGE = f"{API}/staff/usage"


def customer(client, mail, email):
    r = verify(client, sign_up(client, mail, email).params["code"], email=email)
    assert r.status_code == 200, r.text
    return SimpleCookie(r.headers["set-cookie"])["__Secure-rt"].value


def opened(client, rt, ua, via=None):
    headers = {**ORIGIN, "cookie": f"__Secure-rt={rt}", "user-agent": ua}
    assert client.post(f"{API}/auth/refresh", params={"via": via} if via else {}, headers=headers).status_code == 200


def as_dict(xs):
    return {x["bucket"]: x["people"] for x in xs}


def test_counts_people_by_way_and_device_with_the_overlap(env):  # noqa: F811
    client, idp, mail, admin, asha, owner, _ = env
    bala = customer(client, mail, "bala@example.com")
    chitra = customer(client, mail, "chitra@example.com")
    opened(client, bala, ANDROID)
    opened(client, bala, ANDROID, via="installed")
    opened(client, chitra, WINDOWS)
    opened(client, chitra, IPHONE)
    # A company account's row from before the team site existed is left out.
    with admin.begin() as c:
        c.execute(
            text(
                "insert into identity.usage_months (month, user_id, channel, os)"
                " select date_trunc('month', now() at time zone 'Asia/Kolkata')::date, id, 'computer_browser', 'mac' from identity.users"
                " where staff_role is not null"
            )
        )
    r = client.get(USAGE, headers=owner)
    assert r.status_code == 200, r.text
    (m,) = r.json()["months"]
    assert m["people"] == 2
    assert as_dict(m["channels"]) == {"phone_browser": 2, "installed": 1, "computer_browser": 1}
    assert as_dict(m["devices"]) == {"android": 1, "windows": 1, "ios": 1}
    assert as_dict(m["ways"]) == {"2+": 2}
    assert "example" not in r.text


def test_months_older_than_twelve_are_not_shown_and_an_empty_list_is_fine(env):  # noqa: F811
    client, *_, owner, _ = env
    assert client.get(USAGE, headers=owner).json() == {"months": []}
    admin = env[3]
    with admin.begin() as c:  # the UTC month, because the page's twelve months are counted back from it
        c.execute(
            text(
                "insert into identity.usage_months (month, user_id, channel, os)"
                " select (date_trunc('month', now()) - interval '12 months')::date, id, 'installed', 'ios'"
                " from identity.users where email = :e"
            ),
            {"e": ASHA},
        )
    assert client.get(USAGE, headers=owner).json() == {"months": []}


@pytest.mark.parametrize(("role", "status"), [("marketing", 200), ("product", 200), ("support", 404)])
def test_only_roles_that_see_numbers_get_it(env, role, status):  # noqa: F811
    client = env[0]
    assert client.get(USAGE, headers=hire(env, role)).status_code == status


def test_a_customer_gets_404_and_the_function_gives_them_nothing(env):  # noqa: F811
    client, _, _, admin, asha, _, _ = env
    assert client.get(USAGE, headers=asha).status_code == 404
    with admin.begin() as c:
        c.execute(
            text(
                "insert into identity.usage_months select date_trunc('month', now() at time zone 'Asia/Kolkata')::date, id, 'installed', 'ios'"
                " from identity.users where email = :e"
            ),
            {"e": ASHA},
        )
        c.execute(text("set local role app_rw"))
        assert c.execute(text("select count(*) from identity.auth_usage_counts(12)")).scalar() == 0
