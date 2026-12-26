"""The team metrics dashboards (D-194): GET /staff/metrics and /staff/metrics/list on PostgreSQL as app_rw.

Counts and lists for roles that cover customer numbers; business names for all of them, owners' emails only for roles
that cover email lists, and opening such a list is audited. Skipped unless PG_ADMIN_URL points at a disposable server.
"""

import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from .auth_env import sign_up, verify
from .conftest import PG_ADMIN_URL
from .test_staff_postgres import API, ASHA, env, hire  # noqa: F401  (env is a fixture)

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")

METRICS = f"{API}/staff/metrics"


def kpis(body):
    return {k["key"]: (k["count"], k["before"]) for k in body["kpis"]}


def steps(body):
    return {s["key"]: s["people"] for s in body["funnel"]}


def act(admin, business_id, action, *, user=ASHA, days_ago=0, grant=False):
    with admin.begin() as c:
        c.execute(
            text(
                "insert into platform.audit_log (id, business_id, user_id, support_grant_id, action, target_kind,"
                " request_id, at)"
                " select :i, :b, u.id, case when :g then gen_random_uuid() end, :a, 'test', 'test',"
                "        now() - make_interval(days => :d)"
                " from identity.users u where u.email = :e"
            ),
            {"i": uuid.uuid4(), "b": business_id, "a": action, "e": user, "d": days_ago, "g": grant},
        )


def test_the_owner_sees_counts_compared_with_the_period_before(env):  # noqa: F811
    client, _, mail, admin, _, owner, biz = env
    assert verify(client, sign_up(client, mail, "bala@example.com").params["code"], email="bala@example.com").status_code == 200
    act(admin, biz, "imports.upload_received")
    act(admin, biz, "filing.period_files_made")
    act(admin, biz, "returns.filed")
    act(admin, biz, "draft.created", days_ago=40)  # in the period before
    r = client.get(METRICS, headers=owner)
    assert r.status_code == 200, r.text
    body = r.json()
    assert kpis(body) == {
        "active_businesses": (1, 1),
        "new_signups": (2, 0),
        "new_businesses": (1, 0),
        "active_people": (2, 1),  # signing up counts as being active
        "invoices": (0, 0),
        "returns_prepared": (1, 0),
    }
    assert steps(body) == {"signed_up": 2, "added_business": 1, "first_value": 1, "prepared": 1, "filed": 1}
    assert (date.fromisoformat(body["period"]["end"]) - date.fromisoformat(body["period"]["start"])).days == 30
    assert body["previous"]["end"] == body["period"]["start"]
    assert len(body["daily"]) == 30 and body["daily"][-1]["businesses"] == 1
    assert body["can_see_emails"] is True
    assert "example" not in r.text  # counts only


def test_what_company_accounts_and_support_access_did_is_not_counted(env):  # noqa: F811
    client, _, _, admin, _, owner, biz = env
    act(admin, biz, "filing.period_files_made", grant=True)  # support acting inside the business
    act(admin, None, "staff.emails_viewed", user="admin@company.example")
    body = client.get(METRICS, headers=owner).json()
    assert kpis(body)["returns_prepared"] == (0, 0)
    assert kpis(body)["new_signups"][0] == 1  # the company account is not a sign-up


def test_filters_narrow_every_number(env):  # noqa: F811
    client, _, _, _, _, owner, _ = env
    month = date.today().strftime("%Y-%m")
    assert kpis(client.get(METRICS, params={"cohort": month}, headers=owner).json())["new_businesses"][0] == 1
    assert kpis(client.get(METRICS, params={"cohort": "2020-01"}, headers=owner).json())["new_businesses"][0] == 0
    assert kpis(client.get(METRICS, params={"market": "meesho"}, headers=owner).json())["new_businesses"][0] == 0
    assert kpis(client.get(METRICS, params={"device": "installed"}, headers=owner).json())["new_signups"][0] == 0
    assert kpis(client.get(METRICS, params={"group": "no_business"}, headers=owner).json())["new_businesses"][0] == 0
    assert client.get(METRICS, params={"cohort": "26-12"}, headers=owner).status_code == 422
    today = date.today()
    bad = {"start": today.isoformat(), "end": (today - timedelta(days=1)).isoformat()}
    assert client.get(METRICS, params=bad, headers=owner).status_code == 422
    long = {"start": (today - timedelta(days=500)).isoformat(), "end": today.isoformat()}
    assert client.get(METRICS, params=long, headers=owner).status_code == 422


def test_product_sees_business_names_but_no_emails_and_marketing_sees_emails_on_the_audit_log(env):  # noqa: F811
    client, _, _, admin, _, _, _ = env
    product = client.get(f"{METRICS}/list", params={"metric": "new_businesses"}, headers=hire(env, "product"))
    assert product.status_code == 200, product.text
    (row,) = product.json()["rows"]
    assert row["business_name"] and row["email"] is None and row["group"]
    assert product.json()["emails_shown"] is False
    marketing = client.get(f"{METRICS}/list", params={"metric": "funnel.signed_up"}, headers=hire(env, "marketing"))
    assert [x["email"] for x in marketing.json()["rows"]] == [ASHA]
    assert marketing.headers["cache-control"] == "no-store"
    with admin.connect() as c:
        seen = c.execute(
            text("select data->>'metric', data->>'count' from platform.audit_log where action = 'staff.emails_viewed'")
        ).all()
    assert [tuple(s) for s in seen] == [("funnel.signed_up", "1")]


@pytest.mark.parametrize(("role", "status"), [("marketing", 200), ("product", 200), ("support", 404)])
def test_only_roles_that_see_numbers_get_it(env, role, status):  # noqa: F811
    client = env[0]
    me = hire(env, role)
    assert client.get(METRICS, headers=me).status_code == status
    assert client.get(f"{METRICS}/list", params={"metric": "active_people"}, headers=me).status_code == status


def test_a_customer_gets_404_and_the_function_gives_app_rw_nothing(env):  # noqa: F811
    client, _, _, admin, asha, _, _ = env
    assert client.get(METRICS, headers=asha).status_code == 404
    assert client.get(f"{METRICS}/list", params={"metric": "active_people"}, headers=asha).status_code == 404
    with admin.begin() as c:
        c.execute(text("set local role app_rw"))
        today = date.today()
        n = c.execute(
            text("select count(*) from identity.auth_metrics_rows(:f, :t)"), {"f": today - timedelta(days=1), "t": today}
        ).scalar()
        assert n == 0
        for table in ("platform.audit_log", "sales.documents"):
            # app_rw's own policies scope these to a bound tenant: unbound, it reads nothing.
            assert c.execute(text(f"select count(*) from {table}")).scalar() == 0
