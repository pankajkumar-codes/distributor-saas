"""Outbox and jobs on PostgreSQL, as app_rw with FORCE row-level security (LLD-0 §3.7,
§4.5; HLD §7; AC-9, AC-16). The queue is FakeQueue throughout; no AWS is touched.

Skipped unless PG_ADMIN_URL points at a disposable server.
"""

import os
import threading
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, make_url, text
from sqlalchemy.exc import DBAPIError, ProgrammingError
from sqlalchemy.orm import sessionmaker

from platform_common import jobs, outbox
from platform_common import uow as uow_mod
from platform_common.queue import FakeQueue, set_queue
from platform_common.uow import Principal, unit_of_work

ADMIN_URL = os.environ.get("PG_ADMIN_URL")
pytestmark = pytest.mark.skipif(not ADMIN_URL, reason="PG_ADMIN_URL not set")
ROOT = Path(__file__).resolve().parents[3]
MIGRATIONS = ROOT / "libs" / "platform_common" / "migrations"
BOOTSTRAP = ROOT / "migrator" / "migrator" / "bootstrap.sql"
A, B = uuid.uuid4(), uuid.uuid4()
ASHA, RAVI = uuid.uuid4(), uuid.uuid4()
CALLS: list[tuple] = []
STATE = {}


# Handlers used by these tests. Each records what it saw.
@jobs.handler("test.ok")
def _ok(ctx: jobs.JobContext) -> dict:
    seen = ctx.uow.tx.execute(text("select count(*), count(distinct business_id) from platform.jobs")).one()
    CALLS.append(("ok", ctx.job_id, ctx.uow.principal.business_id, ctx.uow.principal.user_id, tuple(seen)))
    return {"seen_jobs": seen[0]}


@jobs.handler("test.flaky")
def _flaky(ctx: jobs.JobContext) -> dict:
    CALLS.append(("flaky", ctx.job_id, ctx.attempt))
    ctx.uow.tx.execute(text("update platform.jobs set error_code = 'half-done' where id = :i"), {"i": ctx.job_id})
    if ctx.attempt == 1:
        raise RuntimeError("transient")
    return {}


@jobs.handler("test.bad_file")
def _bad(ctx: jobs.JobContext) -> dict:
    raise jobs.JobFailed("bad_file")


def _dead(ctx: jobs.JobContext) -> None:
    CALLS.append(("gave_up", ctx.job_id, ctx.uow.principal.business_id))


@jobs.handler("test.dies", gave_up=_dead)
def _dies(ctx: jobs.JobContext) -> dict:
    CALLS.append(("dies", ctx.job_id, ctx.attempt))
    raise RuntimeError("no answer")


def _broken(ctx: jobs.JobContext) -> None:
    raise RuntimeError("can't settle")


@jobs.handler("test.dies_badly", gave_up=_broken)
def _dies_badly(ctx: jobs.JobContext) -> dict:
    return {}


@jobs.handler("test.progress")
def _progress(ctx: jobs.JobContext) -> dict:
    ctx.progress(3, 10)
    # Another transaction sees the progress while this one is still open.
    with STATE["admin"].connect() as c:
        STATE["seen_progress"] = c.execute(
            text("select progress_done, progress_total, status from platform.jobs where id = :i"), {"i": ctx.job_id}
        ).one()
    return {}


@pytest.fixture(scope="module")
def db():
    dbname = f"t_{uuid.uuid4().hex[:10]}"
    admin = create_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f"create database {dbname}"))
    url = make_url(ADMIN_URL).set(database=dbname)
    owner = create_engine(url, isolation_level="AUTOCOMMIT")
    with owner.connect() as c:
        raw = c.connection.driver_connection  # psycopg, no placeholder parsing
        raw.execute(BOOTSTRAP.read_text())
        for f in sorted(MIGRATIONS.glob("*.sql")):
            raw.execute(f.read_text())
    eng = create_engine(url)

    @event.listens_for(eng, "connect")
    def _as_app_rw(dbapi_conn, _):
        with dbapi_conn.cursor() as cur:
            cur.execute("set role app_rw")
        dbapi_conn.commit()

    uow_mod.set_session_factory(sessionmaker(bind=eng, expire_on_commit=False))
    STATE["admin"] = owner
    yield owner
    uow_mod.set_session_factory(None)
    set_queue(None)
    eng.dispose()
    owner.dispose()
    with admin.connect() as c:
        c.execute(text(f"drop database {dbname} with (force)"))


@pytest.fixture()
def queue(db):
    q = FakeQueue()
    set_queue(q)
    CALLS.clear()
    yield q
    set_queue(None)


def P(business=A, user=ASHA, grant=None):
    return Principal(user_sub="sub", request_id="req-1", user_id=user, business_id=business, support_grant_id=grant)


def create(type_="test.ok", business=A, user=ASHA, key=None) -> uuid.UUID:
    with unit_of_work(P(business, user)) as uow:
        return jobs.create(uow, type_, natural_key=key)


def job(db, job_id):
    with db.connect() as c:
        return c.execute(text("select * from platform.jobs where id = :i"), {"i": job_id}).one()


def handle(q):
    return q.drain(jobs.handle_message)


# --- create, send, dedupe -----------------------------------------------------------


def test_create_sends_one_message_after_commit_and_marks_it_sent(db, queue):
    job_id = create()
    [m] = queue.sent
    assert m["type"] == "job.run" and m["job_id"] == str(job_id) and m["business_id"] == str(A)
    assert m["request_id"] == "req-1" and set(m) == {"type", "job_id", "outbox_id", "business_id", "request_id"}
    with db.connect() as c:
        sent_at = c.execute(text("select sent_at from platform.outbox where id = :i"), {"i": m["outbox_id"]}).scalar()
    assert sent_at is not None
    assert job(db, job_id).status == "queued" and job(db, job_id).actor_user_id == ASHA


def test_a_rolled_back_request_sends_nothing(db, queue):
    with pytest.raises(RuntimeError):
        with unit_of_work(P()) as uow:
            jobs.create(uow, "test.ok")
            raise RuntimeError("route failed")
    assert queue.sent == []


def test_the_same_natural_key_returns_the_same_job_within_a_business_only(db, queue):
    first = create(key="upload-1")
    assert create(key="upload-1") == first
    assert len(queue.sent) == 1
    other = create(business=B, user=RAVI, key="upload-1")
    assert other != first


def test_latest_is_the_newest_job_of_that_type_and_prefix_in_this_business_only(db, queue):
    one, two = create(key="doc-1:1"), create(key="doc-1:2")
    create(key="doc-2:1")
    other = create(business=B, user=RAVI, key="doc-1:3")
    with unit_of_work(P(), read_only=True) as uow:
        assert jobs.latest(uow, "test.ok", "doc-1:").id == two != one
        assert jobs.latest(uow, "test.ok", "doc-9:") is None
        assert jobs.latest(uow, "test.other", "doc-1:") is None
    with unit_of_work(P(business=B, user=RAVI), read_only=True) as uow:
        assert jobs.latest(uow, "test.ok", "doc-1:").id == other


def test_unknown_job_types_and_non_id_payloads_are_refused(db, queue):
    with pytest.raises(ValueError, match="no handler"):
        create("test.nobody")
    with unit_of_work(P()) as uow, pytest.raises(ValueError, match="IDs only"):
        outbox.emit(uow, "job.run", {"email": "a@b.c"})


# --- running ------------------------------------------------------------------------


def test_a_job_runs_once_in_its_own_business_however_often_it_is_delivered(db, queue):
    """AC-9 and AC-16: the second delivery is acknowledged without work, and the
    handler's unit of work sees only its own business's rows."""
    create(business=B, user=RAVI)
    job_id = create()
    message = queue.sent[-1]
    queue.sent.append(dict(message))  # SQS delivers twice
    assert handle(queue) == ["done", "done", "skipped"]
    a_calls = [c for c in CALLS if c[1] == job_id]
    assert len(a_calls) == 1
    _, _, business, actor, (seen, businesses) = a_calls[0]
    assert (business, actor, businesses) == (A, ASHA, 1)
    row = job(db, job_id)
    assert (row.status, row.attempt, row.result) == ("done", 1, {"seen_jobs": seen})


def test_the_message_business_is_not_trusted(db, queue):
    job_id = create()
    m = queue.sent.pop()
    m["business_id"] = str(B)
    assert jobs.handle_message(m) == "done"
    assert [c[2] for c in CALLS if c[1] == job_id] == [A]  # from claim_job, not the message


def test_a_failing_attempt_rolls_back_and_is_retried(db, queue):
    job_id = create("test.flaky")
    m = queue.sent[-1]
    assert jobs.handle_message(m) == "retry"
    row = job(db, job_id)
    assert (row.status, row.attempt, row.error_code) == ("failed_retryable", 1, "error")  # 'half-done' rolled back
    assert jobs.handle_message(m) == "done"
    row = job(db, job_id)
    assert (row.status, row.attempt, row.error_code) == ("done", 2, None)


def test_a_permanent_failure_is_not_retried(db, queue):
    job_id = create("test.bad_file")
    assert handle(queue) == ["failed"]
    assert (job(db, job_id).status, job(db, job_id).error_code) == ("failed", "bad_file")
    assert jobs.run(job_id) == "skipped"


def test_a_running_job_is_left_alone_until_its_lease_passes(db, queue):
    job_id = create()
    with db.connect() as c:
        c.execute(text("update platform.jobs set status = 'running', attempt = 1,"
                       " lease_until = now() + interval '5 minutes' where id = :i"), {"i": job_id})
    assert jobs.run(job_id) == "skipped"
    with db.connect() as c:  # the first attempt crashed; its lease runs out
        c.execute(text("update platform.jobs set lease_until = now() - interval '1 second' where id = :i"),
                  {"i": job_id})
    assert jobs.run(job_id) == "done"
    assert job(db, job_id).attempt == 2


def test_attempts_past_the_limit_fail_the_job(db, queue):
    job_id = create()
    with db.connect() as c:
        c.execute(text("update platform.jobs set status = 'failed_retryable', attempt = :n where id = :i"),
                  {"n": jobs.MAX_ATTEMPTS, "i": job_id})
    assert jobs.run(job_id) == "failed"
    assert (job(db, job_id).status, job(db, job_id).error_code) == ("failed", "attempts_exhausted")
    assert not [c for c in CALLS if c[1] == job_id]


def test_progress_is_visible_while_the_handler_runs(db, queue):
    create("test.progress")
    assert handle(queue) == ["done"]
    assert tuple(STATE["seen_progress"]) == (3, 10, "running")


def test_two_workers_claiming_at_once_run_the_job_once(db, queue):
    job_id = create()
    results = []
    threads = [threading.Thread(target=lambda: results.append(jobs.run(job_id))) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["done", "skipped", "skipped", "skipped"]


# --- outbox sweep -------------------------------------------------------------------


class Broken:
    def send(self, body):
        raise ConnectionError("SQS unreachable")


def test_the_sweep_resends_what_the_after_commit_send_lost(db, queue):
    set_queue(Broken())
    job_id = create()  # the after-commit send fails; the commit stands (logged)
    assert job(db, job_id).status == "queued"
    set_queue(queue)
    assert outbox.sweep() == 0  # not yet 30 s old
    with db.connect() as c:
        c.execute(text("update platform.outbox set created_at = now() - interval '1 minute' where sent_at is null"))
    assert outbox.sweep() == 1
    assert queue.sent[-1]["job_id"] == str(job_id)
    assert outbox.sweep() == 0  # marked sent
    assert handle(queue) == ["done"]


# --- jobs still waiting are sent again (#945) ---------------------------------------


def age(db, job_id, **cols):
    """Sets when things happened to a job, in minutes ago, and clears every other job out of the way."""
    sets = ", ".join(f"{k} = now() - make_interval(secs => {float(m) * 60})" for k, m in cols.items())
    with db.connect() as c:
        c.execute(text("update platform.jobs set status = 'done' where id <> :i"), {"i": job_id})
        c.execute(text(f"update platform.jobs set {sets} where id = :i"), {"i": job_id})


def held_up(db, queue, type_="test.ok"):
    """A job whose message was sent and then lost."""
    job_id = create(type_)
    queue.sent.clear()
    return job_id


def test_a_job_whose_message_was_held_up_is_sent_again_and_runs_once(db, queue):
    job_id = held_up(db, queue)
    late = {"type": "job.run", "job_id": str(job_id), "request_id": "req-1"}  # SQS still has it, and gives it back later
    age(db, job_id, created_at=1)
    assert jobs.resend() == 0  # a minute is an ordinary wait
    age(db, job_id, created_at=2.1)
    assert jobs.resend() == 1
    [m] = queue.sent
    assert m == {"type": "job.run", "job_id": str(job_id), "business_id": str(A), "request_id": "jobs.resend"}
    assert jobs.resend() == 0  # just sent
    queue.sent.append(late)
    assert handle(queue) == ["done", "skipped"]
    assert len([c for c in CALLS if c[1] == job_id]) == 1
    assert jobs.resend() == 0  # finished


def test_the_gap_between_two_sends_doubles_and_an_old_job_is_left_alone(db, queue):
    job_id = held_up(db, queue)
    age(db, job_id, created_at=12, resent_at=5)  # sent 7 minutes in: the next is due 7 minutes after that
    assert jobs.resend() == 0
    age(db, job_id, created_at=15, resent_at=8)
    assert jobs.resend() == 1
    age(db, job_id, created_at=8 * 24 * 60, resent_at=7 * 24 * 60)
    assert jobs.resend() == 0


def test_a_job_whose_worker_died_is_picked_up_once_its_lease_runs_out_and_gives_one_result(db, queue):
    job_id = held_up(db, queue)
    with db.connect() as c:
        c.execute(text("update platform.jobs set status = 'running', attempt = 1 where id = :i"), {"i": job_id})
    age(db, job_id, created_at=20, lease_until=-1)  # still leased: the worker may be alive
    assert jobs.resend() == 0
    age(db, job_id, created_at=20, lease_until=1)
    assert jobs.resend() == 1 and jobs.resend() == 0
    queue.sent.append(dict(queue.sent[0]))
    assert handle(queue) == ["done", "skipped"]
    assert (job(db, job_id).status, job(db, job_id).attempt) == ("done", 2)
    assert len([c for c in CALLS if c[1] == job_id]) == 1


def test_a_failed_attempt_waits_longer_each_time(db, queue):
    job_id = held_up(db, queue)
    with db.connect() as c:
        c.execute(text("update platform.jobs set status = 'failed_retryable', attempt = 2 where id = :i"), {"i": job_id})
    age(db, job_id, created_at=30, updated_at=7)
    assert jobs.resend() == 0  # 8 minutes after a second failure
    age(db, job_id, created_at=30, updated_at=9)
    assert jobs.resend() == 1


def test_two_sweeps_at_once_send_a_job_once(db, queue):
    job_id = held_up(db, queue)
    age(db, job_id, created_at=5)
    threads = [threading.Thread(target=jobs.resend) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(queue.sent) == 1


def test_a_job_that_never_answers_ends_and_settles_what_it_was_about(db, queue):
    job_id = held_up(db, queue, "test.dies")
    for _ in range(jobs.MAX_ATTEMPTS - 1):
        assert jobs.run(job_id) == "retry"
    with db.connect() as c:  # the last attempt's worker was killed, so nothing was written down
        c.execute(text("update platform.jobs set status = 'running', attempt = :n, lease_until = now() - interval '1 minute'"
                       " where id = :i"), {"n": jobs.MAX_ATTEMPTS, "i": job_id})
    age(db, job_id, created_at=60)
    assert jobs.resend() == 1 and handle(queue) == ["failed"]
    assert ("gave_up", job_id, A) in CALLS
    assert (job(db, job_id).status, job(db, job_id).error_code) == ("failed", "attempts_exhausted")
    assert jobs.resend() == 0


def test_a_job_ends_even_when_giving_up_fails(db, queue):
    job_id = held_up(db, queue, "test.dies_badly")
    with db.connect() as c:
        c.execute(text("update platform.jobs set status = 'failed_retryable', attempt = 5 where id = :i"), {"i": job_id})
    assert jobs.run(job_id) == "failed" and job(db, job_id).status == "failed"


# --- what app_rw and app_ro can do directly ---------------------------------------


def test_rls_hides_other_businesses_and_support_principals_see_nothing(db, queue):
    a_job = create()
    with unit_of_work(P(business=B, user=RAVI)) as uow:
        assert jobs.get(uow, a_job) is None
        assert all(j.id != a_job for j in jobs.recent(uow))
        assert uow.tx.execute(text("select count(*) from platform.jobs where id = :i"), {"i": a_job}).scalar() == 0
        assert uow.tx.execute(text("select count(*) from platform.outbox where business_id = :b"), {"b": A}).scalar() == 0
    with unit_of_work(P(), read_only=True) as uow:
        assert jobs.get(uow, a_job).id == a_job  # app_ro reads its own business
    with unit_of_work(P(grant=uuid.uuid4())) as uow:
        assert jobs.get(uow, a_job) is None
    with pytest.raises(ProgrammingError, match="row-level security"):
        with unit_of_work(P(business=B, user=RAVI)) as uow:
            uow.tx.execute(text("insert into platform.jobs (id, business_id, type) values (:i, :b, 'test.ok')"),
                           {"i": uuid.uuid4(), "b": A})


def test_app_rw_cannot_claim_by_hand_or_change_attempts_and_app_ro_cannot_claim(db, queue):
    job_id = create()
    with pytest.raises(ProgrammingError, match="permission denied"):
        with unit_of_work(P()) as uow:
            uow.tx.execute(text("update platform.jobs set attempt = 0, lease_until = null where id = :i"),
                           {"i": job_id})
    with pytest.raises(DBAPIError, match="permission denied"):
        with unit_of_work(P(), read_only=True) as uow:
            uow.tx.execute(text("select * from platform.claim_job(:i, 60)"), {"i": job_id})
    with db.connect() as c:
        public = c.execute(text(
            "select count(*) from information_schema.routine_privileges where routine_schema = 'platform'"
            " and routine_name in ('claim_job', 'sweep_outbox', 'mark_outbox_sent', 'resend_jobs') and grantee = 'PUBLIC'"
        )).scalar()
        owners = {r[0] for r in c.execute(text(
            "select pg_get_userbyid(proowner) from pg_proc where proname in"
            " ('claim_job', 'sweep_outbox', 'mark_outbox_sent', 'resend_jobs')"))}
    assert public == 0 and owners == {"platform_ops"}
