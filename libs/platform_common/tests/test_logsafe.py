"""Database errors put no values in logs (security audit item 19).

PostgreSQL's own message carries values (`DETAIL:  Key (gstin)=(...) already exists`,
`Failing row contains (...)`), and SQLAlchemy prints bound parameters unless
`hide_parameters` is on. These tests log real errors through a real handler and read the
text that would reach CloudWatch.

The PostgreSQL tests are skipped unless PG_ADMIN_URL points at a disposable server.
"""

import io
import logging
import os

import pytest
from sqlalchemy import create_engine, text

from platform_common import db, logsafe

SECRET = "19SECRETGSTIN1Z5"
OTHER = "Asha Traders Pvt Ltd"
PG_ADMIN_URL = os.environ.get("PG_ADMIN_URL")


def _logged(fn) -> str:
    """Run `fn`, log what it raises the way the app does, and return the formatted log text."""
    logsafe.install()
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    log = logging.getLogger("test_logsafe")
    log.addHandler(handler)
    log.propagate = False
    try:
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            log.exception("job failed")
            log.error("caught %s", exc)
            try:
                raise RuntimeError("wrapped") from exc
            except RuntimeError:
                log.exception("wrapped failure")
        else:
            raise AssertionError("expected a database error")
    finally:
        log.removeHandler(handler)
    return stream.getvalue()


def _violations(engine):
    with engine.begin() as c:
        c.execute(text("create table t (g varchar(20) unique, name text, n int check (n > 0))"))
        c.execute(text("insert into t values (:g, :name, 1)"), {"g": SECRET, "name": OTHER})

    def unique():
        with engine.begin() as c:
            c.execute(text("insert into t values (:g, :name, 1)"), {"g": SECRET, "name": OTHER})

    def check():
        with engine.begin() as c:
            c.execute(text("insert into t values (:g, :name, -5)"), {"g": "X" + SECRET[1:], "name": OTHER})

    return unique, check


def test_the_app_engine_hides_bound_parameters(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite+pysqlite:///:memory:")
    db.engine.cache_clear()
    try:
        assert db.engine().hide_parameters is True
    finally:
        db.engine.cache_clear()


def test_importing_db_installs_the_log_scrubber():
    record = logging.getLogRecordFactory()("x", logging.ERROR, __file__, 1, "m", (), None)
    assert logsafe._installed and isinstance(record, logging.LogRecord)


def test_sqlite_errors_log_no_values():
    unique, check = _violations(create_engine("sqlite+pysqlite:///:memory:"))  # parameters NOT hidden here
    for fn in (unique, check):
        out = _logged(fn)
        assert SECRET[2:] not in out and OTHER not in out, out
        assert "DatabaseErrorWithheld" in out and "IntegrityError" in out
        assert "insert into t values" in out  # the statement, with placeholders, is still there for debugging
        assert "wrapped" in out  # a non-database exception in the chain keeps its own message


def test_a_non_database_error_is_left_alone():
    def boom():
        raise ValueError("plain message 42")

    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    log = logging.getLogger("test_logsafe_plain")
    log.addHandler(handler)
    log.propagate = False
    logsafe.install()
    try:
        boom()
    except ValueError:
        log.exception("failed")
    finally:
        log.removeHandler(handler)
    assert "ValueError: plain message 42" in stream.getvalue()


@pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")
def test_postgresql_detail_text_never_reaches_the_log():
    admin = create_engine(PG_ADMIN_URL, isolation_level="AUTOCOMMIT")
    name = "logsafe_test"
    with admin.connect() as c:
        c.execute(text(f"drop database if exists {name}"))
        c.execute(text(f"create database {name}"))
    url = admin.url.set(database=name)
    engine = create_engine(url)  # parameters NOT hidden: the scrubber alone must keep values out
    try:
        unique, check = _violations(engine)
        out_unique, out_check = _logged(unique), _logged(check)
        for out in (out_unique, out_check):
            assert SECRET[2:] not in out and OTHER not in out, out
            assert "DETAIL" not in out and "Failing row" not in out
        assert "sqlstate=23505" in out_unique and "constraint=t_g_key" in out_unique and "table=t" in out_unique
        assert "sqlstate=23514" in out_check and "constraint=t_n_check" in out_check
    finally:
        engine.dispose()
        with admin.connect() as c:
            c.execute(text(f"drop database if exists {name}"))
        admin.dispose()
