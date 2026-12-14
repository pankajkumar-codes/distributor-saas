"""Erasing a closed business (issue #699 part 3, D-157): the 7-day reminder and the day-30 erase run by the worker's
daily task. Pankaj 2026-12-14: no approval step, and everything goes, invoices and filed returns included.

Here, not in a module's tests, because the task lives in app.account, which no module may import. The fixtures
(conftest.py) are the sales suite's (a shop with alice as owner, adam and cathy as members, and bob's business beside it).

Made-up data. Skipped unless PG_ADMIN_URL points at a disposable server.
"""

import threading
import uuid

import pytest
from sqlalchemy import text

from app.account import closure
from app.modules.identity import interface as identity
from app.modules.filing.tests.test_periods_postgres import choose
from app.modules.filing.tests.test_snapshots_postgres import write
from app.modules.sales.tests.conftest import PG_ADMIN_URL
from app.modules.sales.tests.test_closure_postgres import _close, _download
from app.modules.sales.tests.test_data_export_postgres import _issue
from app.modules.sales.tests.test_drafts_api_postgres import h
from platform_common.clock import get_clock
from platform_common.mail_templates import SUPPORT_EMAIL
from platform_common.storage import business_prefixes, get_store


pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")

KEPT_AUDIT = {"business.closing_started", "business.closing_undone", "business.retention_offer_accepted",
              "business.erased"}


def _tables(pg) -> list[tuple[str, str]]:
    """Every table that names a business, with the column that does."""
    with pg.owner.connect() as c:
        rows = c.execute(text(
            "select c.table_schema, c.table_name, c.column_name from information_schema.columns c"
            " join information_schema.tables t using (table_schema, table_name)"
            " where t.table_type = 'BASE TABLE' and t.table_schema not in ('pg_catalog', 'information_schema')"
            "   and (c.column_name = 'business_id'"
            "        or (c.table_schema, c.table_name, c.column_name) in"
            "           (('identity', 'audit_events', 'tenant_id'), ('platform', 'idempotency_keys', 'scope')))"
            " order by 1, 2"
        )).all()
    return [(f"{s}.{t}", col) for s, t, col in rows]


def _counts(pg, biz) -> dict[str, int]:
    out = {}
    with pg.owner.connect() as c:  # a superuser: row-level security doesn't hide anything from it
        for table, col in _tables(pg):
            out[table] = c.execute(text(f"select count(*) from {table} where {col} = :b"), {"b": biz}).scalar_one()
    return out


def _files(biz) -> int:
    root = get_store().root
    return sum(1 for p in business_prefixes(biz) if (root / p).is_dir() for f in (root / p).rglob("*") if f.is_file())


def _set_erase_after(pg, biz, interval: str):
    with pg.owner.connect() as c:
        c.execute(text(f"update identity.closure_requests set erase_after = now() + interval '{interval}'"
                       " where business_id = :b"), {"b": biz})


def _run(mail):
    clock = get_clock()
    return closure.run_daily(mail, clock.now(), clock.today(), f"test-{uuid.uuid4()}")


def _snapshot(pg, biz):
    """A GSTR-1 snapshot: insert-only filing rows (return_snapshots, snapshot_lines, snapshot_members)."""
    choose(pg, biz, "monthly")
    today = get_clock().today()
    start = today.year if today.month >= 4 else today.year - 1
    rows = pg.client.get(f"/api/v1/b/{biz}/returns", params={"fy": f"{start}-{(start + 1) % 100:02d}"},
                         headers=h("alice")).json()["returns"]
    write(pg, biz, uuid.UUID(next(x["instance_id"] for x in rows if x["form"] == "GSTR1")), purpose="export")


def _closed(pg, biz, jobs_q, *, snapshot=False):
    _issue(pg, biz)  # an issued invoice: insert-only sales rows, the number series, a draft that is finalized
    if snapshot:
        _snapshot(pg, biz)
    _download(pg, biz, jobs_q)  # a ZIP in S3, a job row, an audit row
    r = _close(pg, biz)
    assert r.status_code == 202, r.text


def test_day_30_erases_every_row_and_file_of_that_business_only(closing):
    pg, biz, other, jobs_q, mail, _ = closing
    _issue(pg, other, "bob")
    _closed(pg, biz, jobs_q, snapshot=True)
    before = _counts(pg, biz)
    assert before["filing.return_snapshots"] == 1 and before["filing.snapshot_lines"] >= 1
    assert before["sales.documents"] == 1 and before["identity.memberships"] == 3 and before["platform.jobs"] >= 1
    assert _files(biz) >= 1
    theirs = _counts(pg, other)
    _set_erase_after(pg, biz, "-1 minute")
    mail.sent.clear()

    assert _run(mail) == {"enabled": True, "due": 1, "reminded": 0, "erased": 1, "failed": 0}

    left = {t: n for t, n in _counts(pg, biz).items() if n}
    assert left == {"identity.closure_requests": 1, "platform.audit_log": 2}  # the closing and the erase, nothing else
    assert _files(biz) == 0
    assert _counts(pg, other) == theirs
    with pg.owner.connect() as c:
        b = c.execute(text("select status, name, closed_at from identity.businesses where id = :b"), {"b": biz}).one()
        req = c.execute(text("select reasons, comment, phone, erased_at from identity.closure_requests"
                             " where business_id = :b"), {"b": biz}).one()
        actions = c.execute(text("select action, data from platform.audit_log where business_id = :b order by at"),
                            {"b": biz}).all()
    assert (b.status, b.name) == ("closed", None) and b.closed_at is not None
    assert req.reasons == ["too_expensive", "other"] and (req.comment, req.phone) == (None, None) and req.erased_at
    assert [a.action for a in actions] == ["business.closing_started", "business.erased"]
    assert actions[1].data["rows"] == sum(before.values()) - 1 - 1 and actions[1].data["files"] >= 1  # minus the 2 kept
    assert {t for t, _, _ in mail.sent} == {"closure_erased", "closure_erased_support"}
    assert mail.last("closure_erased_support", SUPPORT_EMAIL)["files"] == str(actions[1].data["files"])

    # Gone for everyone: the owner can't open it, and it isn't in anyone's list.
    assert pg.client.get(f"/api/v1/b/{biz}/closure", headers=h("alice")).status_code == 404
    assert pg.client.get("/api/v1/me/businesses", headers=h("alice")).json()["businesses"] == []
    # Nothing is left to do the next day.
    assert _run(mail) == {"enabled": True, "due": 0, "reminded": 0, "erased": 0, "failed": 0}


def test_one_reminder_seven_days_before(closing):
    pg, biz, _, jobs_q, mail, _ = closing
    _closed(pg, biz, jobs_q)
    _set_erase_after(pg, biz, "8 days")
    mail.sent.clear()
    assert _run(mail)["due"] == 0 and mail.sent == []
    _set_erase_after(pg, biz, "6 days 23 hours")
    assert _run(mail) == {"enabled": True, "due": 1, "reminded": 1, "erased": 0, "failed": 0}
    assert [t for t, _, _ in mail.sent] == ["closure_reminder"]
    assert mail.sent[0][2]["link"].endswith(f"/b/{biz}/settings/data")
    assert _run(mail)["reminded"] == 0 and len(mail.sent) == 1  # once only
    assert _counts(pg, biz)["sales.documents"] == 1  # nothing erased


def test_undone_and_switched_off_erase_nothing(closing):
    pg, biz, _, jobs_q, mail, _ = closing
    _closed(pg, biz, jobs_q)
    _set_erase_after(pg, biz, "-1 minute")
    with pg.owner.connect() as c:
        c.execute(text("update refdata.values set value = 'false' where key = 'account.closure.enabled'"))
        c.execute(text("insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)"
                       " values (:i, 'test', '{}', 0, 0, 1)"), {"i": uuid.uuid4()})
    assert _run(mail) == {"enabled": False}
    assert _counts(pg, biz)["sales.documents"] == 1
    with pg.owner.connect() as c:
        c.execute(text("update refdata.values set value = 'true' where key = 'account.closure.enabled'"))
        c.execute(text("insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)"
                       " values (:i, 'test', '{}', 0, 0, 1)"), {"i": uuid.uuid4()})
    assert pg.client.delete(f"/api/v1/b/{biz}/closure", headers=h("alice")).status_code == 204
    assert _run(mail)["due"] == 0
    assert _counts(pg, biz)["sales.documents"] == 1


def test_a_failed_file_delete_leaves_the_database_for_tomorrow(closing):
    pg, biz, _, jobs_q, mail, monkeypatch = closing
    _closed(pg, biz, jobs_q)
    _set_erase_after(pg, biz, "-1 minute")
    before = _counts(pg, biz)

    def refuse(_b):
        raise RuntimeError("S3 is down")

    monkeypatch.setattr(get_store(), "delete_business", refuse)
    assert _run(mail)["failed"] == 1
    assert _counts(pg, biz) == before
    monkeypatch.undo()
    assert _run(mail)["erased"] == 1


def test_an_undo_during_the_erase_waits_and_then_finds_nothing_to_undo(closing):
    """Staff on #708: the erase holds the closing lock from its re-check through files and rows, so an undo that
    arrives meanwhile waits, and never gets back a business whose files are gone."""
    pg, biz, _, jobs_q, mail, monkeypatch = closing
    _closed(pg, biz, jobs_q)
    _set_erase_after(pg, biz, "-1 minute")
    store, seen = get_store(), {}
    real = store.delete_business
    undo = threading.Thread(target=lambda: seen.setdefault(
        "undo", pg.client.delete(f"/api/v1/b/{biz}/closure", headers=h("alice"))))

    def delete_while_undo_waits(b):
        undo.start()
        undo.join(timeout=1.5)
        seen["undo_waited"] = undo.is_alive()
        return real(b)

    monkeypatch.setattr(store, "delete_business", delete_while_undo_waits)
    assert _run(mail)["erased"] == 1
    undo.join(timeout=30)
    assert seen["undo_waited"] is True
    assert seen["undo"].status_code in (404, 409)  # the business is gone; nothing was undone
    with pg.owner.connect() as c:
        assert c.execute(text("select status from identity.businesses where id = :b"), {"b": biz}).scalar_one() == "closed"


def test_an_undo_after_the_list_is_read_keeps_every_file_and_row(closing):
    """The other order: the owner undoes after the task read its list but before it reached this business."""
    pg, biz, _, jobs_q, mail, monkeypatch = closing
    _closed(pg, biz, jobs_q)
    _set_erase_after(pg, biz, "-1 minute")
    before, files = _counts(pg, biz), _files(biz)
    real = identity.closure.due

    def due_then_undo(tx, days):
        listed = real(tx, days)
        got = []  # in its own thread: this one is inside the task's unit of work
        t = threading.Thread(target=lambda: got.append(
            pg.client.delete(f"/api/v1/b/{biz}/closure", headers=h("alice")).status_code))
        t.start()
        t.join(timeout=30)
        assert got == [204]
        return listed

    monkeypatch.setattr(identity.closure, "due", due_then_undo)
    assert _run(mail) == {"enabled": True, "due": 1, "reminded": 0, "erased": 0, "failed": 0}
    assert _files(biz) == files
    after = _counts(pg, biz)
    assert after["sales.documents"] == before["sales.documents"] == 1 and after["identity.memberships"] == 3


def test_the_database_refuses_a_business_that_is_not_due(closing):
    pg, biz, other, jobs_q, _, _ = closing
    _closed(pg, biz, jobs_q)  # closing, but 30 days away
    for target in (biz, other):  # and bob's business isn't closing at all
        with pg.app_rw.connect() as c, pytest.raises(Exception, match="not due for erasure"):
            c.execute(text("select identity.erase_closed_business(:b)"), {"b": target})
    # app_rw can't reach the rows itself, whatever it sets
    with pg.app_rw.connect() as c, pytest.raises(Exception, match="permission denied"):
        c.execute(text("select set_config('erasure.business', :b, false)"), {"b": str(biz)})
        c.execute(text("delete from sales.documents where business_id = :b"), {"b": biz})


def test_every_table_that_names_a_business_is_erased_or_kept_on_purpose(closing):
    pg = closing[0]
    with pg.owner.connect() as c:
        source = c.execute(text("select prosrc from pg_proc where proname = 'erase_closed_business'")).scalar_one()
        policies = {(r.tbl, r.polname) for r in c.execute(text(
            "select polrelid::regclass::text as tbl, polname from pg_policy"
            " where 'erasure_owner'::regrole = any(polroles)"))}
    named = {t for t, _ in _tables(pg)}
    erased = {t for t in named if f"['{t.split('.')[0]}', '{t.split('.')[1]}'," in source} | {"imports.uploads"}
    assert named - erased == {"identity.closure_requests"}, "add the new table to identity.erase_closed_business"
    for t in erased:
        assert {(t, "erasure_select"), (t, "erasure_delete")} <= policies, t
