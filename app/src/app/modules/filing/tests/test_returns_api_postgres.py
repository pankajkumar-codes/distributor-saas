"""GET /b/{id}/returns (LLD-5 §11): the FY's returns with server-computed due dates."""

import uuid
from datetime import datetime

import pytest
from sqlalchemy import text

from .conftest import PG_ADMIN_URL, as_user, new_business
from .test_periods_postgres import choose

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")


@pytest.fixture()
def api(pg):
    from app import api as app_api
    from platform_common.clock import IST, FrozenClock, get_clock

    app_api.app.dependency_overrides[get_clock] = lambda: FrozenClock(datetime(2026, 11, 15, 12, 0, tzinfo=IST))
    return pg, new_business(pg, "alice")


def add_member(pg, bid, sub, role):
    with pg.owner.connect() as c:
        uid = c.execute(text("select identity.dev_ensure_user(:s)"), {"s": sub}).scalar()
        c.execute(
            text(
                "insert into identity.memberships (id, business_id, user_id, role, status)"
                " values (:i, :b, :u, :r, 'active')"
            ),
            {"i": uuid.uuid4(), "b": bid, "u": uid, "r": role},
        )


def get(pg, bid, sub="alice", fy="2026-27"):
    return pg.client.get(f"/api/v1/b/{bid}/returns", params={"fy": fy}, headers=as_user(sub))


def test_no_frequency_is_an_empty_list(api):
    pg, b = api
    r = get(pg, b)
    assert r.status_code == 200
    assert r.json()["filing_frequency"] is None and r.json()["returns"] == []


def test_quarterly_filer_lists_the_quarter_with_confirmed_dates(api):
    pg, b = api
    choose(pg, b, "quarterly")
    body = get(pg, b).json()
    assert body["filing_frequency"] == "quarterly"
    q = [x for x in body["returns"] if x["form"] in ("GSTR1", "GSTR3B") and x["period"] == "2026-Q3"]
    assert [(x["form"], x["period"], x["period_label"], x["due_date"]) for x in q] == [
        ("GSTR1", "2026-Q3", "Oct–Dec 2026", "2027-01-13"),
        ("GSTR3B", "2026-Q3", "Oct–Dec 2026", "2027-01-24"),
    ]
    # GSTR-1, GSTR-3B and PMT-06 rows are expert_confirmed (#424, D-106); the IFF row is still provisional.
    assert all(x["due_date_confirmed"] is (x["form"] != "IFF") and x["status"] == "open" for x in body["returns"])
    assert all(x["due_date_source_url"] for x in body["returns"])
    assert {x["period"] for x in body["returns"] if x["form"] == "IFF" and x["period"] < "2026-12"} == {
        "2026-10",
        "2026-11",
    }
    assert get(pg, b).json() == body  # idempotent: the same instances


def test_monthly_filer_lists_each_month(api):
    pg, b = api
    choose(pg, b, "monthly")
    got = [(x["form"], x["period"], x["due_date"]) for x in get(pg, b).json()["returns"] if x["period"] == "2026-10"]
    assert got == [("GSTR1", "2026-10", "2026-11-11"), ("GSTR3B", "2026-10", "2026-11-20")]


def test_a_confirmed_refdata_row_flips_the_marker(api):
    pg, b = api
    choose(pg, b, "monthly")
    with pg.owner.connect() as c:
        c.execute(
            text("update refdata.values set status = 'provisional', confirmed_by = null, confirmed_on = null where key = :k"),
            {"k": "due.gstr1.monthly.day"},
        )
    from app.modules.refdata.reader import _reset_cache

    _reset_cache()
    rows = {(x["form"], x["period"]): x for x in get(pg, b).json()["returns"]}
    assert rows[("GSTR1", "2026-10")]["due_date_confirmed"] is False  # a row taken back to provisional
    assert rows[("GSTR1", "2026-10")]["due_date"] == "2026-11-11"  # still shown (D-106)
    assert rows[("GSTR3B", "2026-10")]["due_date_confirmed"] is True


def test_a_ca_can_read_and_a_stranger_gets_404(api):
    pg, b = api
    choose(pg, b, "monthly")
    add_member(pg, b, "carol", "ca")
    assert get(pg, b, "carol").status_code == 200
    new_business(pg, "bob")
    assert get(pg, b, "bob").status_code == 404


def test_a_bad_fy_is_refused(api):
    pg, b = api
    assert get(pg, b, fy="2026-29").status_code == 422
    assert get(pg, b, fy="x").status_code == 422


def test_only_quarters_that_have_started_are_listed(api):
    pg, b = api  # today is 15 Nov 2026: Q3 has started, Q4 (Jan-Mar) has not
    choose(pg, b, "monthly")
    periods = {x["period"] for x in get(pg, b).json()["returns"]}
    assert periods == {"2026-10", "2026-11", "2026-12"}


def test_a_frequency_change_for_next_quarter_is_not_blocked_by_early_rows(api):
    """Review of #118: monthly now, quarterly from 1 Jan. Q4 must hold the quarterly
    GSTR-1 and GSTR-3B and no monthly rows, which an early read would have left behind."""
    from app import api as app_api
    from platform_common.clock import IST, FrozenClock, get_clock

    pg, b = api
    choose(pg, b, "monthly")
    get(pg, b)
    choose(pg, b, "quarterly", effective_from="2027-01-01")
    app_api.app.dependency_overrides[get_clock] = lambda: FrozenClock(datetime(2027, 1, 15, 12, 0, tzinfo=IST))
    q4 = [x for x in get(pg, b).json()["returns"] if x["period_start"] >= "2027-01-01"]
    assert [(x["form"], x["period"]) for x in q4 if x["form"] in ("GSTR1", "GSTR3B")] == [
        ("GSTR1", "2026-Q4"),
        ("GSTR3B", "2026-Q4"),
    ]
    assert {x["form"] for x in q4} == {"IFF", "PMT06", "GSTR1", "GSTR3B"}


def test_a_support_grant_read_before_any_instance_exists_is_empty_not_a_500(api):
    pg, b = api
    choose(pg, b, "monthly")
    with pg.owner.connect() as c:
        uid = c.execute(text("select identity.dev_ensure_user('sam-support')")).scalar()
        c.execute(text("update identity.users set is_support = true, totp_enabled_at = now() where id = :u"), {"u": uid})
        c.execute(
            text("insert into identity.support_grants (id, business_id, granted_by, starts_at, expires_at, sections)"
                 " values (:g, :b, :u, now() - interval '1 hour', now() + interval '23 hours', '{returns}')"),
            {"g": uuid.uuid4(), "b": b, "u": scalar_user(pg)},
        )
    r = get(pg, b, "sam-support")
    assert r.status_code == 200 and r.json()["returns"] == []
    assert len(get(pg, b).json()["returns"]) == 6  # the owner's read creates them; support then sees them
    assert len(get(pg, b, "sam-support").json()["returns"]) == 6


def scalar_user(pg):
    from .conftest import user_id

    return user_id(pg.owner, "alice")


def test_each_return_says_the_india_date_it_was_made(api):
    # #672: Home counts a return as overdue only when it came due on or after this date.
    from datetime import datetime
    from zoneinfo import ZoneInfo

    pg, b = api
    choose(pg, b, "monthly")
    made = datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()
    rows = get(pg, b).json()["returns"]
    assert rows and {x["created_on"] for x in rows} == {made}


def test_each_return_says_whether_it_holds_the_sellers_work(api):
    # #859: a month past due at sign-up still leads on Home and Your GST filing once it holds the seller's work.
    pg, b = api
    choose(pg, b, "monthly")
    rows = get(pg, b).json()["returns"]
    assert rows and not any(x["has_work"] for x in rows)
    first = rows[0]["instance_id"]
    with pg.owner.begin() as c:  # a Table 13 confirmation is one kind of work (periods.has_work)
        c.execute(
            text("insert into filing.table13_confirmations (id, business_id, instance_id, version, build_fingerprint, created_by)"
                 " values (:id, :b, :i, 1, repeat('a', 64), :u)"),
            {"id": uuid.uuid4(), "b": b, "i": first, "u": scalar_user(pg)},
        )
    rows = get(pg, b).json()["returns"]
    assert {x["instance_id"] for x in rows if x["has_work"]} == {first}


def set_taxpayer(pg, b, kind, sub="alice"):
    url, who = f"/api/v1/b/{b}/profile", as_user(sub)
    seen = pg.client.get(url, headers=who).json()
    return pg.client.patch(url, json={"taxpayer_type": kind}, headers={**who, "If-Match": str(seen["version"])})


def test_a_composition_taxpayer_gets_no_return_built_but_keeps_the_list(api):  # #869
    pg, b = api
    choose(pg, b, "monthly")
    gstr1 = next(x for x in get(pg, b).json()["returns"] if (x["form"], x["period"]) == ("GSTR1", "2026-10"))
    page = f"/api/v1/b/{b}/returns/{gstr1['instance_id']}"
    assert pg.client.get(page, headers=as_user("alice")).status_code == 200  # not asked yet: works as before
    r = set_taxpayer(pg, b, "composition")
    assert r.status_code == 200 and r.json()["profile"]["taxpayer_type"] == "composition", r.text
    refused = pg.client.get(page, headers=as_user("alice"))
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "taxpayer_type_not_supported"
    assert "regular GST taxpayers only" in refused.json()["error"]["message"]
    worksheet = pg.client.get(f"{page}/worksheet", headers=as_user("alice"))
    assert worksheet.status_code == 409
    assert get(pg, b).status_code == 200  # the due-date list stays
    assert pg.client.get(f"/api/v1/b/{b}/plan", headers=as_user("alice")).status_code == 200
    assert set_taxpayer(pg, b, "regular").status_code == 200
    assert pg.client.get(page, headers=as_user("alice")).status_code == 200
