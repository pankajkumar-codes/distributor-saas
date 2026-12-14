"""Uploaded files go after the annual return (#706, docs/ANNUAL_RETURN.md section 8) on PostgreSQL as app_rw.

Alice's business recorded FY 2026-27 as filed. That year's annual return is due on 31-12-2027, so the planned date is
30-01-2028 (30 days), with the final warning 7 days before. Files are objects in a LocalObjectStore whose modified time
is set by the test. Skipped unless PG_ADMIN_URL is set.
"""

import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.modules.filing import interface as filing
from platform_common.clock import IST
from platform_common.mailer import FakeMailer
from platform_common.mail_templates import render
from platform_common.storage import LocalObjectStore, key_for, set_store

from .conftest import PG_ADMIN_URL, scalar, seed_member, user_id
from .test_annual_postgres import FY, at, code, get, post, year  # noqa: F401 (year is a fixture)

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")

ORIGIN = "https://app.example.test"


def files_switch(pg, on: bool):
    with pg.owner.begin() as c:
        c.execute(text("update refdata.values set value = :v where key = 'annual.uploads.delete.enabled'"),
                  {"v": "true" if on else "false"})  # fmt: skip
        c.execute(text("insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)"
                       " values (:i, 'test', '{}', 0, 0, 1)"), {"i": uuid.uuid4()})  # fmt: skip


def put(store, b, when: datetime) -> str:
    key = key_for(b, "uploads", uuid.uuid4())
    store.put(b, key, b"file", "text/csv")
    os.utime(store.root / key, (when.timestamp(), when.timestamp()))
    return key


@pytest.fixture()
def shop(year, tmp_path):  # noqa: F811
    """The `year` business with three uploads: two in FY 2026-27 (one in its last hour) and one an hour into the next year.
    The first has its imports.uploads row."""
    pg, b = year
    store = LocalObjectStore(tmp_path)
    set_store(store)
    keys = [put(store, b, datetime(2026, 10, 5, 10, 0, tzinfo=IST)), put(store, b, datetime(2027, 3, 31, 23, 0, tzinfo=IST)),
            put(store, b, datetime(2027, 4, 1, 1, 0, tzinfo=IST))]  # fmt: skip
    with pg.owner.begin() as c:
        c.execute(text("insert into imports.uploads (id, business_id, section, s3_key, file_name, size_bytes, status,"
                       " created_by) values (:i, :b, 'amazon', :k, 'mtr.csv', 4, 'stored', :u)"),
                  {"i": uuid.uuid4(), "b": b, "k": keys[0], "u": user_id(pg.owner, "alice")})  # fmt: skip
    try:
        yield pg, b, store, keys
    finally:
        set_store(None)
        files_switch(pg, True)


def run(store, on: date):
    mail = FakeMailer()
    return filing.run_annual_file_cleanup(mail, store, on, ORIGIN, "test-annual-files"), mail


def filed(pg, b):
    r = post(pg, b, f"/{FY}/filed", {"filed_on": "2027-04-10", "arn": "AA190427000001X"})
    assert r.status_code == 200, r.text
    return r.json()


def stored(store, keys):
    return [(store.root / k).is_file() for k in keys]


def test_nothing_is_warned_or_deleted_until_the_annual_return_is_recorded(shop):
    pg, b, store, keys = shop
    files = get(pg, b, f"/{FY}").json()["files"]
    assert files == {"count": 2, "keep": False, "delete_on": None, "deleted": 0, "deleted_on": None}
    out, mail = run(store, date(2028, 6, 1))  # long after the due date
    assert out == {"enabled": True, "businesses": 1, "warned": 0, "deleted": 0, "failed": 0} and mail.sent == []
    assert stored(store, keys) == [True, True, True]


def test_two_warnings_then_the_years_files_go_and_everything_else_stays(shop):
    pg, b, store, keys = shop
    assert filed(pg, b)["files"]["delete_on"] == "2028-01-30"
    out, mail = run(store, date(2027, 12, 25))
    assert (out["warned"], out["deleted"]) == (1, 0)
    [(template, to, params)] = mail.sent
    assert (template, to) == ("annual_files_delete", scalar(pg.owner, "select email from identity.users where cognito_sub = 'alice'"))
    assert params == {"business_name": "Test Traders", "fy": "FY 2026-27", "files": "2 files", "delete_on": "30-01-2028",
                      "link": f"{ORIGIN}/b/{b}/annual-returns/{FY}"}  # fmt: skip
    subject, body = render(template, params)
    assert subject == "Your uploaded files for FY 2026-27 will be deleted on 30-01-2028" and "Keep my files" in body
    assert run(store, date(2027, 12, 26))[1].sent == []  # one first warning per owner
    assert run(store, date(2028, 1, 22))[1].sent == []  # eight days before: not the final warning yet
    out, mail = run(store, date(2028, 1, 23))
    assert out["warned"] == 1 and mail.sent[0][2]["delete_on"] == "30-01-2028"
    out, mail = run(store, date(2028, 1, 29))
    assert (out["warned"], out["deleted"]) == (0, 0) and stored(store, keys) == [True, True, True]

    out, mail = run(store, date(2028, 1, 30))
    assert (out["warned"], out["deleted"], out["failed"]) == (0, 2, 0) and mail.sent == []
    assert stored(store, keys) == [False, False, True]  # the next year's file is not this year's
    assert scalar(pg.owner, "select count(*) from imports.uploads where business_id = :b and raw_deleted_at is not null", b=b) == 1
    assert scalar(pg.owner, "select status from imports.uploads where business_id = :b", b=b) == "stored"  # the row stays
    row = scalar(pg.owner, "select user_id::text || '|' || data::text from platform.audit_log where business_id = :b"
                           " and action = 'annual_return.files_deleted'", b=b)  # fmt: skip
    assert row is None  # user_id is null: the task did it, no person
    assert scalar(pg.owner, "select data::text from platform.audit_log where business_id = :b and user_id is null"
                            " and action = 'annual_return.files_deleted'", b=b) in ('{"fy": "2026-27", "files": 2}',
                                                                                    '{"files": 2, "fy": "2026-27"}')  # fmt: skip
    files = get(pg, b, f"/{FY}").json()["files"]
    assert files == {"count": 0, "keep": False, "delete_on": "2028-01-30", "deleted": 2, "deleted_on": "2028-01-30"}
    assert run(store, date(2028, 1, 31))[0]["deleted"] == 0  # nothing left for the year
    # The worksheet and the outcome are untouched.
    assert get(pg, b, f"/{FY}").json()["outcome"]["kind"] == "filed"


def test_a_late_final_warning_moves_the_deletion_later(shop):
    pg, b, store, keys = shop
    filed(pg, b)
    out, mail = run(store, date(2028, 2, 10))  # the task first runs after the planned date
    assert (out["warned"], out["deleted"]) == (1, 0)
    assert mail.sent[0][2]["delete_on"] == "17-02-2028"
    assert run(store, date(2028, 2, 16))[0]["deleted"] == 0
    assert run(store, date(2028, 2, 17))[0]["deleted"] == 2


def test_a_new_owner_is_warned_before_anything_goes(shop):
    pg, b, store, keys = shop
    filed(pg, b)
    run(store, date(2028, 1, 23))
    seed_member(pg, b, "dave", "owner")
    out, mail = run(store, date(2028, 1, 30))  # Alice's warning is old enough, Dave has none
    assert (out["warned"], out["deleted"]) == (1, 0) and mail.sent[0][2]["delete_on"] == "06-02-2028"
    assert run(store, date(2028, 2, 5))[0]["deleted"] == 0
    assert run(store, date(2028, 2, 6))[0]["deleted"] == 2


def test_keep_my_files_stops_the_plan_and_releasing_starts_it_afresh(shop):
    pg, b, store, keys = shop
    filed(pg, b)
    run(store, date(2028, 1, 23))
    at(pg, datetime(2028, 1, 25, 12, 0, tzinfo=IST))
    r = post(pg, b, f"/{FY}/keep-files", {"keep": True})
    assert r.status_code == 200 and r.json()["files"] == {"count": 2, "keep": True, "delete_on": None, "deleted": 0,
                                                          "deleted_on": None}  # fmt: skip
    post(pg, b, f"/{FY}/keep-files", {"keep": True})  # the same answer again writes nothing
    assert scalar(pg.owner, "select count(*) from filing.annual_file_events where business_id = :b and kind = 'hold_on'", b=b) == 1
    out, mail = run(store, date(2028, 3, 1))
    assert (out["warned"], out["deleted"]) == (0, 0) and stored(store, keys) == [True, True, True]

    at(pg, datetime(2028, 3, 2, 12, 0, tzinfo=IST))
    assert post(pg, b, f"/{FY}/keep-files", {"keep": False}).json()["files"]["delete_on"] == "2028-04-01"
    out, mail = run(store, date(2028, 3, 2))  # a new planned date: the first warning goes again
    assert out["warned"] == 1 and mail.sent[0][2]["delete_on"] == "01-04-2028"
    assert run(store, date(2028, 3, 31))[0] == {"enabled": True, "businesses": 1, "warned": 1, "deleted": 0, "failed": 0}
    assert run(store, date(2028, 4, 7))[0]["deleted"] == 2
    actions = scalar(pg.owner, "select string_agg(action, ',' order by at) from platform.audit_log where business_id = :b"
                               " and action like 'annual_return.files_%'", b=b)  # fmt: skip
    assert actions == "annual_return.files_kept,annual_return.files_released,annual_return.files_deleted"


def test_a_reopened_return_deletes_nothing(shop):
    pg, b, store, keys = shop
    filed(pg, b)
    run(store, date(2028, 1, 23))
    assert post(pg, b, f"/{FY}/reopen", {"reason": "Recorded by mistake"}).status_code == 200
    assert get(pg, b, f"/{FY}").json()["files"]["delete_on"] is None
    out, mail = run(store, date(2028, 2, 20))
    assert (out["warned"], out["deleted"]) == (0, 0) and stored(store, keys) == [True, True, True]


def test_either_switch_off_does_nothing(shop):
    pg, b, store, keys = shop
    filed(pg, b)
    files_switch(pg, False)
    assert get(pg, b, f"/{FY}").json()["files"] is None
    assert post(pg, b, f"/{FY}/keep-files", {"keep": True}).status_code == 404
    assert run(store, date(2028, 2, 20))[0] == {"enabled": False}
    files_switch(pg, True)
    from .test_annual_postgres import switch

    switch(pg, False)
    assert run(store, date(2028, 2, 20))[0] == {"enabled": False}
    assert stored(store, keys) == [True, True, True]
    switch(pg, True)


def test_another_business_and_other_roles_cannot_hold_or_release(shop):
    pg, b, store, keys = shop
    filed(pg, b)
    assert post(pg, b, f"/{FY}/keep-files", {"keep": True}, sub="bob").status_code == 404
    seed_member(pg, b, "erin", "billing")  # no "mark a return filed" permission
    r = post(pg, b, f"/{FY}/keep-files", {"keep": True}, sub="erin")
    assert r.status_code in (403, 404), r.text
    assert post(pg, b, f"/{FY}/keep-files", {"keep": True, "extra": 1}).status_code == 422
    assert scalar(pg.owner, "select count(*) from filing.annual_file_events where business_id = :b", b=b) == 0


def test_the_file_records_cannot_be_edited_or_removed(shop):
    pg, b, store, keys = shop
    filed(pg, b)
    post(pg, b, f"/{FY}/keep-files", {"keep": True})
    for sql in ("update filing.annual_file_events set kind = 'hold_off'", "delete from filing.annual_file_events"):
        with pytest.raises(DBAPIError), pg.owner.begin() as c:
            c.execute(text(sql))


def ready(pg, b, store):
    """Filed, both warnings sent: the files are due on 30-01-2028."""
    filed(pg, b)
    run(store, date(2028, 1, 23))
    at(pg, datetime(2028, 1, 30, 9, 0, tzinfo=IST))


@pytest.mark.parametrize(("tail", "body"), [("keep-files", {"keep": True}), ("reopen", {"reason": "Open notice"})])
def test_a_hold_or_reopen_that_lands_before_the_task_locks_the_year_stops_the_delete(shop, monkeypatch, tail, body):
    """The task reads the plan only after it holds the year's locks, so what was written just before wins."""
    from app.modules.filing import annual_files

    pg, b, store, keys = shop
    ready(pg, b, store)
    real, done = annual_files._lock, []

    def lock_after_the_customer(tx, gstin, fy):
        if not done:  # once, and in its own thread: a request is its own unit of work (and takes this lock itself)
            done.append(None)
            with ThreadPoolExecutor(max_workers=1) as pool:
                done[0] = pool.submit(post, pg, b, f"/{FY}/{tail}", body).result(timeout=30).status_code
        real(tx, gstin, fy)

    monkeypatch.setattr(annual_files, "_lock", lock_after_the_customer)
    out, _ = run(store, date(2028, 1, 30))
    assert done == [200] and out["deleted"] == 0 and out["failed"] == 0
    assert stored(store, keys) == [True, True, True]


@pytest.mark.parametrize(("tail", "body"), [("keep-files", {"keep": True}), ("reopen", {"reason": "Open notice"})])
def test_a_hold_or_reopen_that_starts_during_the_delete_waits_and_finds_the_files_gone(shop, tail, body):
    """While the task holds the year's locks a hold or a reopen cannot be written; it goes through once the delete is
    recorded, and the page then says the files were deleted."""
    pg, b, store, keys = shop
    ready(pg, b, store)
    seen = {}

    class Slow:
        def __init__(self, inner):
            self.inner = inner

        def __getattr__(self, name):
            return getattr(self.inner, name)

        def delete(self, business_id, key):
            if "request" not in seen:  # the customer acts while the first file is being deleted
                seen["request"] = pool.submit(post, pg, b, f"/{FY}/{tail}", body)
                try:
                    seen["request"].result(timeout=1)
                    seen["waited"] = False
                except TimeoutError:
                    seen["waited"] = True
            self.inner.delete(business_id, key)

    with ThreadPoolExecutor(max_workers=1) as pool:
        out, _ = run(Slow(store), date(2028, 1, 30))
        r = seen["request"].result(timeout=30)
    assert seen["waited"] is True and out["deleted"] == 2 and out["failed"] == 0
    assert r.status_code == 200 and stored(store, keys) == [False, False, True]
    files = r.json()["files"]
    assert (files["count"], files["deleted"], files["deleted_on"]) == (0, 2, "2028-01-30")
    kinds = scalar(pg.owner, "select string_agg(kind, ',' order by at, id) from filing.annual_file_events"
                             " where business_id = :b and kind in ('deleted', 'hold_on')", b=b)  # fmt: skip
    assert kinds == ("deleted,hold_on" if tail == "keep-files" else "deleted")


def test_a_delete_that_was_never_recorded_is_repaired_on_the_next_run(shop):
    """The files went from storage but the run failed before it recorded that: the next run marks the upload row."""
    pg, b, store, keys = shop
    ready(pg, b, store)
    for key in keys[:2]:
        store.delete(b, key)
    out, _ = run(store, date(2028, 1, 31))
    assert (out["deleted"], out["failed"]) == (0, 0)
    assert scalar(pg.owner, "select count(*) from imports.uploads where business_id = :b and raw_deleted_at is not null", b=b) == 1
