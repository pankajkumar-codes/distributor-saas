"""The team metrics dashboards (D-196): GET /staff/metrics and /staff/metrics/list on PostgreSQL as app_rw.

Counts and lists for roles that cover customer numbers; business names for all of them, owners' emails only for roles
that cover email lists, and opening such a list is audited. Skipped unless PG_ADMIN_URL points at a disposable server.
"""

import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from platform_common.clock import Clock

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
    month = Clock().today().strftime("%Y-%m")
    assert kpis(client.get(METRICS, params={"cohort": month}, headers=owner).json())["new_businesses"][0] == 1
    assert kpis(client.get(METRICS, params={"cohort": "2020-01"}, headers=owner).json())["new_businesses"][0] == 0
    assert kpis(client.get(METRICS, params={"market": "meesho"}, headers=owner).json())["new_businesses"][0] == 0
    assert kpis(client.get(METRICS, params={"device": "installed"}, headers=owner).json())["new_signups"][0] == 0
    assert kpis(client.get(METRICS, params={"group": "no_business"}, headers=owner).json())["new_businesses"][0] == 0
    assert client.get(METRICS, params={"cohort": "26-12"}, headers=owner).status_code == 422
    today = Clock().today()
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
    with admin.connect() as c:  # every list names businesses, so every opening is logged, with no names
        listed = c.execute(text(
            "select data::text, data->>'metric', data->>'count' from platform.audit_log"
            " where action = 'staff.customers_listed' order by at")).all()
    assert [(r[1], r[2]) for r in listed] == [("new_businesses", "1"), ("funnel.signed_up", "1")]
    assert all("Asha" not in r[0] and "@" not in r[0] for r in listed)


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
        today = Clock().today()
        n = c.execute(
            text("select count(*) from identity.auth_metrics_rows(:f, :t)"), {"f": today - timedelta(days=1), "t": today}
        ).scalar()
        assert n == 0
        for table in ("platform.audit_log", "sales.documents"):
            # app_rw's own policies scope these to a bound tenant: unbound, it reads nothing.
            assert c.execute(text(f"select count(*) from {table}")).scalar() == 0


def test_feature_use_segments_and_retention(env):  # noqa: F811
    client, _, _, admin, _, owner, biz = env
    act(admin, biz, "payment.recorded")
    act(admin, biz, "imports.gstr2b_file_received")
    body = client.get(METRICS, headers=owner).json()
    features = {f["key"]: f["businesses"] for f in body["features"]}
    assert features["payments"] == 1 and features["gstr2b"] == 1 and features["stock"] == 0
    segments = {s["key"]: s["count"] for s in body["segments"]}
    # A business made today is not "stuck" yet, nor quiet; nothing is closing.
    assert segments == {"went_quiet": 0, "stuck_after_setup": 0, "no_business": 0, "never_prepared": 1, "closing": 0}
    (latest, *_older) = body["retention"]
    assert latest["people"] == 1 and latest["active_pct"] == [100]
    listed = client.get(f"{METRICS}/list", params={"metric": "segment.never_prepared"}, headers=owner).json()
    assert listed["found"] == 1


def test_a_business_quiet_for_weeks_is_in_went_quiet(env):  # noqa: F811
    client, _, _, admin, _, owner, biz = env
    with admin.begin() as c:
        c.execute(text("update identity.businesses set created_at = now() - interval '60 days' where id = :b"), {"b": biz})
        c.execute(text("update platform.audit_log set at = now() - interval '30 days' where business_id = :b"), {"b": biz})
        c.execute(text("update identity.sessions set last_activity_at = now() - interval '30 days'"
                       " where user_id = (select id from identity.users where email = :e)"), {"e": ASHA})
        c.execute(text("delete from identity.usage_days"))
        c.execute(text("update platform.audit_log set at = now() - interval '30 days' where action = 'auth.signup'"))
    segments = {s["key"]: s["count"] for s in client.get(METRICS, headers=owner).json()["segments"]}
    assert segments["went_quiet"] == 1 and segments["stuck_after_setup"] == 1


def test_visits_are_counted_without_cookies_or_people_and_shown_as_counts(env):  # noqa: F811
    client, _, _, admin, _, owner, _ = env
    ua_phone = "Mozilla/5.0 (Linux; Android 14) Mobile"
    for page, ref in [("/", "https://www.google.com/"), ("/", ""), ("/signup", "https://t.co/x"), ("/nope", "")]:
        r = client.post(f"{API}/auth/visit", content=f'{{"page": "{page}", "referrer": "{ref}"}}',
                        headers={"content-type": "text/plain", "user-agent": ua_phone})
        assert r.status_code == 204
    assert client.post(f"{API}/auth/visit", content="not json", headers={"content-type": "text/plain"}).status_code == 204
    acq = client.get(METRICS, headers=owner).json()["acquisition"]
    assert {x["key"]: x["count"] for x in acq["visits_by_page"]} == {"/": 2, "/signup": 1}
    assert {x["key"]: x["count"] for x in acq["visits_by_site"]} == {"google.com": 1, "t.co": 1, "": 1}
    assert {x["key"]: x["count"] for x in acq["visits_by_device"]} == {"phone": 3}
    assert acq["codes_sent"] == 1  # the customer's own sign-up
    (src,) = acq["sources"]
    assert src["signed_up"] == 1 and src["added_business"] == 1
    cols = {r[0] for r in admin.connect().execute(text(
        "select column_name from information_schema.columns where table_schema = 'identity' and table_name = 'site_visits'"))}
    assert cols == {"day", "page", "referrer", "device", "n"}


def test_a_day_names_at_most_200_sending_sites_then_counts_the_rest_as_other(env):  # noqa: F811
    admin = env[3]
    day = date(2026, 12, 20)
    with admin.begin() as c:
        c.execute(text("insert into identity.site_visits (day, page, referrer, device, n)"
                       " select :d, '/', 'site' || i || '.example', 'phone', 1 from generate_series(1, 200) i"),
                  {"d": day})
        for ref in ["new-site.example", "another.example", "site7.example", "", "new-site.example"]:
            c.execute(text("select identity.auth_count_visit(:d, '/', :r, 'phone')"), {"d": day, "r": ref})
        c.execute(text("select identity.auth_count_visit(:d, '/', 'fresh.example', 'phone')"),
                  {"d": day + timedelta(days=1)})  # a new day starts again
        got = dict(c.execute(text("select referrer, n from identity.site_visits where day = :d"
                                  " and referrer in ('other', 'site7.example', '', 'new-site.example')"),
                             {"d": day}).all())
        sites = c.execute(text("select count(distinct referrer) from identity.site_visits where day = :d"),
                          {"d": day}).scalar()
        nxt = c.execute(text("select referrer from identity.site_visits where day = :d"),
                        {"d": day + timedelta(days=1)}).scalars().all()
    assert got == {"other": 3, "site7.example": 2, "": 1}  # a site already kept that day still counts as itself
    assert sites == 202  # the 200 sites, 'other' and ''
    assert nxt == ["fresh.example"]


def test_agreed_to_tips_and_offers_counts_the_users_choice_by_where_the_newest_yes_was_given(env):  # noqa: F811
    client, _, _, admin, _, owner, _ = env
    body = client.get(METRICS, headers=owner).json()
    assert body["tips"]["agreed"] == 0
    with admin.begin() as c:
        uid = c.execute(text("select id from identity.users where email = :e"), {"e": ASHA}).scalar()
        for source, agreed, days in [("signup", True, 3), ("settings", True, 2), ("ask", False, 1)]:
            c.execute(text("insert into identity.consents (id, user_id, kind, agreed, wording, source, created_at)"
                           " values (gen_random_uuid(), :u, 'tips', :a, 'Send me tips and offers', :s,"
                           " now() - make_interval(days => :d))"), {"u": uid, "a": agreed, "s": source, "d": days})
    body = client.get(METRICS, headers=owner).json()
    assert body["tips"]["agreed"] == 0  # the consents rows are the proof; the choice is users.tips_opt_in
    with admin.begin() as c:
        c.execute(text("update identity.users set tips_opt_in = true where id = :u"), {"u": uid})
        # a company account that agreed is never counted
        c.execute(text("update identity.users set tips_opt_in = true where staff_role is not null"))
    body = client.get(METRICS, headers=hire(env, "product")).json()
    assert body["tips"] == {"agreed": 1, "by_source": [
        {"key": "signup", "count": 0}, {"key": "settings", "count": 1}, {"key": "ask", "count": 0}]}  # a 'no' is not a yes
    assert client.get(METRICS, params={"tips": "no"}, headers=owner).json()["tips"]["agreed"] == 0
    assert kpis(client.get(METRICS, params={"tips": "no"}, headers=owner).json())["new_businesses"][0] == 0
    marketing = hire(env, "marketing", email="m2@company.example")
    listed = client.get(f"{METRICS}/list", params={"metric": "tips.agreed", "tips": "yes"}, headers=marketing).json()
    assert [(r["email"], r["tips"]) for r in listed["rows"]] == [(ASHA, True)]
    assert client.get(METRICS, params={"tips": "maybe"}, headers=owner).status_code == 422


def test_support_numbers_for_support_and_numbers_roles_only(env):  # noqa: F811
    client, _, _, _, asha, owner, _ = env
    assert client.get(f"{METRICS}/support", headers=owner).json()["topics"] == []
    assert client.get(f"{METRICS}/support", headers=hire(env, "support")).status_code == 200
    assert client.get(f"{METRICS}/support", headers=asha).status_code == 404
    assert client.get(METRICS, headers=hire(env, "support", email="s2@company.example")).status_code == 404
