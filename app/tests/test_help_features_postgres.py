"""GET /me/businesses `features`: the switches the Help page reads to choose its answers (#615).

Each is true only while every refdata switch behind it is true; they hide text and nothing else, so each module's own
routes still answer 404 while its switch is off (tested in those modules).
"""

import uuid

import pytest
from sqlalchemy import text

# `pg` (a fresh copy of the migrated database per test, as app_rw) comes from the filing suite via conftest.py.
from app.modules.filing.tests.conftest import PG_ADMIN_URL, as_user, new_business
from app.modules.identity.api_me import FEATURE_SWITCHES

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")


def set_values(pg, values: dict[str, bool]):
    with pg.owner.connect() as c:
        for key, on in values.items():
            n = c.execute(text("update refdata.values set value = :v where key = :k"),
                          {"v": "true" if on else "false", "k": key}).rowcount  # fmt: skip
            assert n >= 1, f"no refdata row for {key}"
        c.execute(
            text("insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)"
                 " values (:i, 'test', '{}', 0, 0, 1)"),
            {"i": uuid.uuid4()},
        )  # fmt: skip


def features(pg, sub="alice"):
    r = pg.client.get("/api/v1/me/businesses", headers=as_user(sub))
    assert r.status_code == 200, r.text
    return r.json()["features"]


def test_shipped_values(pg):
    """As shipped, Amazon returns are on (from 2026-12-08, #630) and so are live invoices (from 2026-12-14, #690,
    D-154); every other feature is off, so Help shows the real-invoice answer and none of the switched-off ones. The
    switch annual.uploads.delete.enabled ships on too (#706), but annual_files stays off with filing.gstr9.enabled."""
    new_business(pg, "alice")
    assert features(pg) == {name: name in ("amazon_returns", "live_invoices") for name in FEATURE_SWITCHES}


@pytest.mark.parametrize("name", sorted(FEATURE_SWITCHES))
def test_each_follows_its_own_switches_only(pg, name):
    new_business(pg, "alice")
    # start from everything off (Amazon and live invoices ship on), then turn on only this feature's switches
    # annual.uploads.delete.enabled also ships on (#706, D-162): alone it shows nothing, because annual_files needs
    # filing.gstr9.enabled too
    shipped_on = (*FEATURE_SWITCHES["amazon_returns"], *FEATURE_SWITCHES["live_invoices"], "annual.uploads.delete.enabled")
    set_values(pg, {**{key: False for key in shipped_on},
                    **{key: True for key in FEATURE_SWITCHES[name]}})  # fmt: skip
    got = features(pg)
    assert got[name] is True
    # a feature built on another one (closing needs the data download) also turns that one on
    keys = set(FEATURE_SWITCHES[name])
    assert [n for n, on in got.items() if on] == [n for n, k in FEATURE_SWITCHES.items() if set(k) <= keys]


def test_amazon_needs_both_reports_confirmed(pg):
    new_business(pg, "alice")
    b2c, b2b = FEATURE_SWITCHES["amazon_returns"]
    set_values(pg, {b2c: True, b2b: False})
    assert features(pg)["amazon_returns"] is False
    set_values(pg, {b2b: True})
    assert features(pg)["amazon_returns"] is True


def test_signed_out_gets_nothing(pg):
    assert pg.client.get("/api/v1/me/businesses").status_code == 401
