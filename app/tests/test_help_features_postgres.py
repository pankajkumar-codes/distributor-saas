"""GET /me/businesses `features`: the switches the Help page reads to choose its answers (#615).

Each is true only while every refdata switch behind it is true; they hide text and nothing else, so each module's own
routes still answer 404 while its switch is off (tested in those modules).
"""

import uuid
from datetime import date
from pathlib import Path

import pytest
import yaml
from platform_common.clock import Clock
from sqlalchemy import text

# `pg` (a fresh copy of the migrated database per test, as app_rw) comes from the filing suite via conftest.py.
from app.modules.filing.tests.conftest import PG_ADMIN_URL, as_user, new_business
from app.modules.identity.api_me import FEATURE_SWITCHES

ROOT = Path(__file__).resolve().parents[2]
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


def _shipped_on_today() -> set[str]:
    """The boolean refdata keys that are "true" on today's business date: for each key the latest row whose
    valid_from is not after today, as value_on reads them."""
    today = Clock().today()
    latest: dict[str, tuple[date, str]] = {}
    for f in sorted((ROOT / "refdata" / "values").glob("*.yaml")):
        for r in yaml.safe_load(f.read_text()) or []:
            if r.get("type") == "boolean" and r["valid_from"] <= today:
                if r["key"] not in latest or r["valid_from"] >= latest[r["key"]][0]:
                    latest[r["key"]] = (r["valid_from"], r["value"])
    return {k for k, (_, v) in latest.items() if v == "true"}


def test_shipped_values(pg):
    """As shipped, Amazon returns are on (from 2026-12-08, #630) and so are live invoices (from 2026-12-14, #690,
    D-154). Every other feature was off until Pankaj turned them all on from 2026-12-15 (#715), so the API is checked
    against the refdata files on today's date rather than a fixed list."""
    new_business(pg, "alice")
    on = _shipped_on_today()
    got = features(pg)
    assert got == {name: all(k in on for k in keys) for name, keys in FEATURE_SWITCHES.items()}
    if Clock().today() >= date(2026, 12, 15):
        assert all(got.values()), "#715 turned every Help feature on"


@pytest.mark.parametrize("name", sorted(FEATURE_SWITCHES))
def test_each_follows_its_own_switches_only(pg, name):
    new_business(pg, "alice")
    # start from every switch off (most ship on from 2026-12-15, #715), then turn on only this feature's switches
    every_key = {key for keys in FEATURE_SWITCHES.values() for key in keys}
    set_values(pg, {**{key: False for key in every_key},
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
