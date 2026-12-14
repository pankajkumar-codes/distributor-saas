"""The free-month offer's yearly cap holds when two accepts overlap (issue #699; Staff on #703).

Over HTTP one session's requests already queue on its session row, so this runs two transactions directly. Each
waits at the count for the other; without the lock both get there, see one earlier month, and grant a third.

Made-up data. Skipped unless PG_ADMIN_URL points at a disposable server.
"""

import threading
import uuid

import pytest
from sqlalchemy import text

from app.account import closure
from app.modules.filing.tests.conftest import PG_ADMIN_URL, new_business
from app.modules.identity import interface as identity
from platform_common.clock import get_clock
from platform_common.errors import Conflict
from platform_common.uow import Principal, unit_of_work

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")


def test_two_offers_at_once_still_stop_at_two(pg, monkeypatch):
    biz = new_business(pg, "alice")
    with pg.owner.begin() as c:
        c.execute(text("update refdata.values set value = 'true'"
                       " where key in ('account.data_export.enabled', 'account.closure.enabled')"))
        c.execute(text("insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)"
                       " values (:i, 'test', '{}', 0, 0, 1)"), {"i": uuid.uuid4()})
        alice = c.execute(text("select id from identity.users where cognito_sub = 'alice'")).scalar_one()
        c.execute(text("insert into identity.retention_credits (id, business_id, kind, months, reason, granted_by)"
                       " values (:i, :b, 'free_filing_month', 1, 'closure_offer', :u)"),
                  {"i": uuid.uuid4(), "b": biz, "u": alice})  # fmt: skip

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
        who = Principal(user_sub="alice", request_id=str(uuid.uuid4()), user_id=alice, business_id=biz, role="owner")
        try:
            with unit_of_work(who) as uow:
                got.append(closure.accept_offer(uow, get_clock().now(), get_clock().today()))
        except Conflict as e:
            got.append(e.code)
        except Exception as e:  # anything else fails the comparison below, with its name
            got.append(repr(e))

    both = [threading.Thread(target=take) for _ in range(2)]
    for t in both:
        t.start()
    for t in both:
        t.join(timeout=30)
    assert sorted(map(str, got)) == ["offer_not_available", "{'months': 1}"]
    with pg.owner.connect() as c:
        n = c.execute(text("select count(*) from identity.retention_credits where business_id = :b"), {"b": biz}).scalar()
    assert n == 2
