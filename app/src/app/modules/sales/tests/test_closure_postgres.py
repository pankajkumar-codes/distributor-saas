"""Closing a business (issue #699 part 2): the survey, the offer and its yearly cap, the download and sign-in checks,
read only while closing, owners only, undo, mails to the owner and support, and the switch.

Made-up data. Skipped unless PG_ADMIN_URL points at a disposable server.
"""

import threading
import uuid

import pytest
from sqlalchemy import text

from app.account import closure
from app.modules.identity import interface as identity
from platform_common import jobs
from platform_common.clock import get_clock
from platform_common.errors import Conflict
from platform_common.mailer import FakeMailer
from platform_common.uow import Principal, unit_of_work

from .conftest import PG_ADMIN_URL
from .test_data_export_postgres import _export_switch, _start, shop  # noqa: F401 (shop is a fixture)
from .test_drafts_api_postgres import h

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")


def _switch(pg, on: bool):
    with pg.owner.connect() as c:
        c.execute(text("update refdata.values set value = :v where key = 'account.closure.enabled'"),
                  {"v": "true" if on else "false"})
        c.execute(text("insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)"
                       " values (:i, 'test', '{}', 0, 0, 1)"), {"i": uuid.uuid4()})


@pytest.fixture()
def closing(shop, monkeypatch):  # noqa: F811
    pg, biz, other, jobs_q, store = shop
    mail = FakeMailer()
    monkeypatch.setattr(identity, "mailer", lambda: mail)
    monkeypatch.setattr(identity, "require_recent_sign_in", lambda *a, **k: None)
    _switch(pg, True)
    try:
        yield pg, biz, other, jobs_q, mail, monkeypatch
    finally:
        _switch(pg, False)


def _download(pg, biz, jobs_q):
    _start(pg, biz)
    jobs_q.drain(jobs.handle_message)


def _state(pg, biz, sub="alice"):
    return pg.client.get(f"/api/v1/b/{biz}/closure", headers=h(sub))


def _close(pg, biz, sub="alice", **over):
    body = {"reasons": ["too_expensive", "other"], "comment": "Line one\nline two", "call_me": True,
            "phone": "+91 98300 00000", "confirm_name": "test traders", "offer_shown": True, **over}
    return pg.client.post(f"/api/v1/b/{biz}/closure", json=body,
                          headers={**h(sub), "idempotency-key": str(uuid.uuid4())})


def _status(pg, biz) -> str:
    with pg.owner.connect() as c:
        return c.execute(text("select status from identity.businesses where id = :b"), {"b": biz}).scalar_one()


def test_closing_needs_a_recent_download_then_turns_the_business_read_only(closing):
    pg, biz, _, jobs_q, mail, _ = closing
    s = _state(pg, biz).json()
    assert (s["closing"], s["download_ready"], s["offer_available"], s["window_days"]) == (False, False, True, 30)
    assert [r["code"] for r in s["reasons"]][-1] == "prefer_not_to_say"
    r = _close(pg, biz)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "export_required")

    _download(pg, biz, jobs_q)
    assert _state(pg, biz).json()["download_ready"] is True
    r = _close(pg, biz)
    assert r.status_code == 202, r.text
    assert _status(pg, biz) == "closing"
    s = _state(pg, biz).json()
    assert s["closing"] and s["erase_after"] and s["call_me"] is True and s["offer_available"] is False

    # read only for the owner: reads work, writes are refused with a clear code, download and undo still work
    assert pg.client.get(f"/api/v1/b/{biz}/products", headers=h("alice")).status_code == 200
    w = pg.client.post(f"/api/v1/b/{biz}/customers", json={"name": "X"},
                       headers={**h("alice"), "idempotency-key": str(uuid.uuid4())})
    assert (w.status_code, w.json()["error"]["code"]) == (409, "business_closing")
    assert _start(pg, biz).status_code == 202
    # other members can't reach it, and it leaves their business list
    assert _state(pg, biz, "adam").status_code == 404
    assert pg.client.get(f"/api/v1/b/{biz}/products", headers=h("adam")).status_code == 404
    listed = pg.client.get("/api/v1/me/businesses", headers=h("adam")).json()["businesses"]
    assert str(biz) not in [b["business_id"] for b in listed]
    mine = pg.client.get("/api/v1/me/businesses", headers=h("alice")).json()["businesses"]
    assert [b["closing"] for b in mine if b["business_id"] == str(biz)] == [True]

    templates = [(t, to) for t, to, _ in mail.sent]
    assert ("closure_requested_support", "support@kartaa.co.in") in templates
    assert [t for t, _ in templates].count("closure_started") == 1
    support = next(p for t, _, p in mail.sent if t == "closure_requested_support")
    assert support["comment"] == "Line one line two" and support["call_me"] == "yes"
    assert support["reasons"] == "Too expensive, Something else" and support["phone"] == "+91 98300 00000"
    with pg.owner.connect() as c:
        row = c.execute(text("select data from platform.audit_log where action = 'business.closing_started'")).one()
    assert row.data["reasons"] == ["too_expensive", "other"] and "comment" not in row.data and "phone" not in row.data

    # a second close while closing is refused
    assert _close(pg, biz).json()["error"]["code"] == "already_closing"


def test_undo_opens_the_business_again_and_mails_both(closing):
    pg, biz, _, jobs_q, mail, _ = closing
    _download(pg, biz, jobs_q)
    assert _close(pg, biz).status_code == 202
    r = pg.client.delete(f"/api/v1/b/{biz}/closure", headers=h("alice"))
    assert r.status_code == 204, r.text
    assert _status(pg, biz) == "active"
    assert _state(pg, biz).json()["closing"] is False
    assert pg.client.get(f"/api/v1/b/{biz}/products", headers=h("adam")).status_code == 200
    assert {t for t, _, _ in mail.sent} >= {"closure_undone", "closure_undone_support"}
    again = pg.client.delete(f"/api/v1/b/{biz}/closure", headers=h("alice"))
    assert again.json()["error"]["code"] == "not_closing"


def test_the_survey_name_and_phone_are_checked(closing):
    pg, biz, _, jobs_q, _, _ = closing
    _download(pg, biz, jobs_q)
    assert _close(pg, biz, confirm_name="Wrong Name").json()["error"]["code"] == "name_mismatch"
    assert _close(pg, biz, reasons=["bogus"]).json()["error"]["code"] == "reasons_required"
    assert _close(pg, biz, phone=None).json()["error"]["code"] == "phone_required"
    assert _status(pg, biz) == "active"
    ok = _close(pg, biz, reasons=["prefer_not_to_say"], call_me=False, phone=None, comment=None)
    assert ok.status_code == 202, ok.text


def test_the_offer_is_capped_at_two_in_twelve_months(closing):
    pg, biz, _, _, _, _ = closing

    def take():
        return pg.client.post(f"/api/v1/b/{biz}/closure/offer", headers={**h("alice"), "idempotency-key": str(uuid.uuid4())})

    assert take().json() == {"months": 1}
    assert take().json() == {"months": 1}
    r = take()
    assert (r.status_code, r.json()["error"]["code"]) == (409, "offer_not_available")
    assert _state(pg, biz).json()["offer_available"] is False
    with pg.owner.connect() as c:
        n = c.execute(text("select count(*) from identity.retention_credits where business_id = :b"), {"b": biz}).scalar()
        old = c.execute(text("update identity.retention_credits set granted_at = now() - interval '366 days'"
                             " where business_id = :b"), {"b": biz}).rowcount
    assert n == 2 and old == 2
    assert _state(pg, biz).json()["offer_available"] is True


def test_two_offers_at_once_still_stop_at_two(closing):
    """Staff on #703: two accepts that overlap must not both count one earlier month. Over HTTP one session's
    requests already queue on its session row, so this runs two transactions directly. Each waits at the count
    for the other; without the lock both get there, see one month, and a third is granted."""
    pg, biz, _, _, _, monkeypatch = closing
    assert pg.client.post(f"/api/v1/b/{biz}/closure/offer",
                          headers={**h("alice"), "idempotency-key": str(uuid.uuid4())}).status_code == 200
    with pg.owner.connect() as c:
        alice = c.execute(text("select id from identity.users where cognito_sub = 'alice'")).scalar_one()
    real, meet = identity.closure.offers_since, threading.Barrier(2)

    def slow_count(uow, since):
        try:
            meet.wait(timeout=2)  # with the lock the other one never arrives: go on alone
        except threading.BrokenBarrierError:
            pass
        return real(uow, since)

    monkeypatch.setattr(identity.closure, "offers_since", slow_count)
    got: list = []

    def take():
        try:
            run_one()
        except Exception as e:  # anything else fails the comparison below, with its name
            got.append(repr(e))

    def run_one():
        who = Principal(user_sub="alice", request_id=str(uuid.uuid4()), user_id=alice,
                        business_id=uuid.UUID(str(biz)), role="owner")
        try:
            with unit_of_work(who) as uow:
                got.append(closure.accept_offer(uow, get_clock().now(), get_clock().today()))
        except Conflict as e:
            got.append(e.code)

    both = [threading.Thread(target=take) for _ in range(2)]
    for t in both:
        t.start()
    for t in both:
        t.join(timeout=30)
    assert sorted(map(str, got)) == ["offer_not_available", "{'months': 1}"]
    with pg.owner.connect() as c:
        n = c.execute(text("select count(*) from identity.retention_credits where business_id = :b"), {"b": biz}).scalar()
    assert n == 2


def test_closing_needs_a_fresh_sign_in(closing):
    pg, biz, _, jobs_q, _, monkeypatch = closing
    _download(pg, biz, jobs_q)

    def refuse(*a, **k):
        raise Conflict("reauth_required", "sign in again to close this business")

    monkeypatch.setattr(identity, "require_recent_sign_in", refuse)
    r = _close(pg, biz)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "reauth_required")
    assert _status(pg, biz) == "active"


@pytest.mark.parametrize("sub", ["adam", "cathy", "bob"])
def test_only_the_owner_may_close(closing, sub):
    pg, biz, _, _, _, _ = closing
    assert _state(pg, biz, sub).status_code == 404
    assert _close(pg, biz, sub).status_code == 404
    assert pg.client.delete(f"/api/v1/b/{biz}/closure", headers=h(sub)).status_code == 404


def test_every_route_is_a_404_while_the_switch_is_off(closing):
    pg, biz, _, _, _, _ = closing
    _switch(pg, False)
    assert _state(pg, biz).status_code == 404
    assert _close(pg, biz).status_code == 404
    assert pg.client.delete(f"/api/v1/b/{biz}/closure", headers=h("alice")).status_code == 404
