"""Without DATABASE_URL, the engine signs IAM tokens, and only on Lambda (D-040)."""

import sys
import types

import pytest

from platform_common import db


def test_iam_login_is_refused_off_lambda(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME", raising=False)
    for name, value in {"DB_HOST": "db.internal", "DB_USER": "app_rw", "DB_NAME": "saas"}.items():
        monkeypatch.setenv(name, value)
    db.engine.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="Lambda only"):
            db.engine()
    finally:
        db.engine.cache_clear()


def test_only_postgresql_urls_get_the_dead_connection_guards():
    """A pooled connection that went dead silently (a sleeping laptop, a paused Docker network) must fail within seconds
    and be replaced, not hang a request until the operating system gives up."""
    opts = db.engine_options("postgresql+psycopg://app_rw@localhost/saas")
    assert opts["connect_args"]["connect_timeout"] == 5
    assert opts["connect_args"]["tcp_user_timeout"] == 5000 and opts["connect_args"]["keepalives"] == 1
    assert opts["pool_pre_ping"] is True and opts["pool_recycle"] == 300
    assert db.engine_options("sqlite+pysqlite:///:memory:") == {}


def test_the_engine_builds_for_sqlite_with_no_connect_arg(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite+pysqlite:///:memory:")
    db.engine.cache_clear()
    try:
        with db.engine().connect():
            pass
    finally:
        db.engine.cache_clear()


def test_both_branches_pass_connect_timeout_and_only_the_url_branch_keepalives(monkeypatch):
    seen = []
    real = db.create_engine
    monkeypatch.setattr(db, "create_engine", lambda url, **kw: (seen.append((str(url), kw)), real(url, **kw))[1])
    # boto3 is not installed in this package's own CI job: a stand-in is enough, nothing is signed or sent.
    fake_boto3 = types.SimpleNamespace(client=lambda *_a, **_k: types.SimpleNamespace(generate_db_auth_token=lambda *a: "t"))
    monkeypatch.setitem(sys.modules, "boto3", fake_boto3)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://app_rw:x@localhost:5432/saas")
    db.engine.cache_clear()
    try:
        db.engine()
        monkeypatch.delenv("DATABASE_URL")
        monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "api")
        for name, value in {"DB_HOST": "db.internal", "DB_USER": "app_rw", "DB_NAME": "saas"}.items():
            monkeypatch.setenv(name, value)
        db.engine.cache_clear()
        db.engine()
    finally:
        db.engine.cache_clear()
    (_, url_kwargs), (_, iam_kwargs) = seen
    assert url_kwargs["connect_args"]["connect_timeout"] == 5 and url_kwargs["connect_args"]["tcp_user_timeout"] == 5000
    # Lambda: the connect timeout (item 29, #753), but no keepalives; its one pooled connection is pre-pinged instead.
    assert iam_kwargs["connect_args"]["connect_timeout"] == 5 and "tcp_user_timeout" not in iam_kwargs["connect_args"]
    assert iam_kwargs["pool_size"] == 1 and iam_kwargs["pool_pre_ping"] is True


def test_lambda_connections_time_out(monkeypatch):
    """Item 29 (#753): on Lambda a connection attempt gives up in 5 s, and a statement or an idle transaction is stopped
    at DB_STATEMENT_TIMEOUT_MS (set by Terraform 4 s under the function's timeout)."""
    monkeypatch.setenv("DB_STATEMENT_TIMEOUT_MS", "25000")
    args = db.lambda_connect_args()
    assert args["sslmode"] == "require" and args["connect_timeout"] == 5
    assert args["options"] == "-c statement_timeout=25000 -c idle_in_transaction_session_timeout=25000"


def test_lambda_without_a_statement_limit_still_has_the_connect_timeout(monkeypatch):
    monkeypatch.delenv("DB_STATEMENT_TIMEOUT_MS", raising=False)
    assert db.lambda_connect_args() == {"sslmode": "require", "connect_timeout": 5}


def test_the_worker_can_wait_longer_for_a_connection(monkeypatch):
    """#945: 25 of a zip's files failed their first try on the 5-second limit."""
    monkeypatch.setenv("DB_CONNECT_TIMEOUT_S", "30")
    assert db.lambda_connect_args()["connect_timeout"] == 30
    monkeypatch.setenv("DB_CONNECT_TIMEOUT_S", "0")
    with pytest.raises(RuntimeError, match="positive"):
        db.lambda_connect_args()


@pytest.mark.parametrize("bad", ["0", "-5"])
def test_a_zero_or_negative_statement_limit_is_refused(monkeypatch, bad):
    monkeypatch.setenv("DB_STATEMENT_TIMEOUT_MS", bad)
    with pytest.raises(RuntimeError, match="positive"):
        db.lambda_connect_args()


def test_the_statement_limit_really_stops_a_slow_query(monkeypatch):
    """The options string is what PostgreSQL applies: a query longer than the limit is cancelled."""
    import os

    from sqlalchemy import create_engine, text
    from sqlalchemy.exc import OperationalError

    url = os.environ.get("PG_ADMIN_URL")
    if not url:
        pytest.skip("PG_ADMIN_URL not set")
    monkeypatch.setenv("DB_STATEMENT_TIMEOUT_MS", "200")
    options = db.lambda_connect_args()["options"]
    eng = create_engine(url, connect_args={"options": options})
    try:
        with eng.connect() as conn:
            assert conn.execute(text("show statement_timeout")).scalar() == "200ms"
            with pytest.raises(OperationalError, match="statement timeout"):
                conn.execute(text("select pg_sleep(2)"))
    finally:
        eng.dispose()
