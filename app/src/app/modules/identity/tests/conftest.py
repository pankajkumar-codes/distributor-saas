import os

os.environ["PLATFORM_ENV"] = "test"
os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"

import sys
import tempfile
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool

from platform_common import db

PG_ADMIN_URL = os.environ.get("PG_ADMIN_URL")
# The current pg_client database as its owner (a superuser, so RLS doesn't apply), for seeding.
PG_OWNER = {}
REPO = Path(__file__).resolve().parents[6]


sys.path.insert(0, str(REPO / "migrator"))
from migrator.handler import ordered  # noqa: E402
from migrator.local import MODULES_DIR, PLATFORM_DIR, collect  # noqa: E402


def _migrations() -> list[Path]:
    """Every module's migrations, laid out and ordered by the migrator itself: identity's
    routes read other modules through their interfaces (business.interface.display_name
    for invites)."""
    with tempfile.TemporaryDirectory() as tmp:
        collect(Path(tmp))
        names = [(m, f.name) for m, f in ordered(Path(tmp))]
    return [(PLATFORM_DIR if m == "platform" else MODULES_DIR / m / "migrations") / name for m, name in names]


MIGRATIONS = _migrations()
BOOTSTRAP = REPO / "migrator" / "migrator" / "bootstrap.sql"
LOCAL_ONLY = REPO / "migrator" / "local_only.sql"


def _no_throttle(monkeypatch, app_api) -> None:
    """These databases are built without refdata (and SQLite has no rate counters), so the per-user API limits
    (app/ratelimits.py, #472) are switched off here. They are tested on the full local database in
    catalog/tests/test_ratelimits_postgres.py; identity's own auth limits are untouched."""
    from app.ratelimits import throttle

    monkeypatch.setitem(app_api.app.dependency_overrides, throttle, lambda: None)


@pytest.fixture()
def client(monkeypatch):
    from sqlalchemy import create_engine

    eng = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    db.engine.cache_clear()
    monkeypatch.setattr(db, "engine", lambda: eng)

    from app import api as app_api
    from app.modules.identity import api as main
    from app.modules.identity.models import Base

    monkeypatch.setattr(main, "engine", lambda: eng)
    main._factory.cache_clear()
    Base.metadata.create_all(eng.execution_options(schema_translate_map={"identity": None}))
    _no_throttle(monkeypatch, app_api)
    yield TestClient(app_api.app)
    main._factory.cache_clear()


def seed_member(business_id, sub: str, role: str, status: str = "active") -> uuid.UUID:
    """A membership written as the database owner, past RLS: test setup only. The
    API adds members only through invitations (LLD-2 §4)."""
    from sqlalchemy import text

    with PG_OWNER["engine"].begin() as c:
        uid = c.execute(text("select identity.dev_ensure_user(:s)"), {"s": sub}).scalar()
        c.execute(
            text(
                "insert into identity.memberships (id, business_id, user_id, user_sub, role, status)"
                " values (:i, :b, :u, :s, :r, :st)"
            ),
            {"i": uuid.uuid4(), "b": business_id, "u": uid, "s": sub, "r": role, "st": status},
        )
    return uid


def as_user(sub: str) -> dict:
    return {"x-debug-user": sub}


@pytest.fixture()
def pg_client(monkeypatch):
    """The identity API on a fresh PostgreSQL database with the real migrations, set up
    the way migrator.local does it, connected as app_rw so row-level security applies."""
    from sqlalchemy import create_engine, make_url, text

    dbname = f"t_{uuid.uuid4().hex[:10]}"
    admin = create_engine(PG_ADMIN_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f"create database {dbname}"))
        c.execute(text("do $$ begin if not exists (select from pg_roles where rolname='rds_iam') then create role rds_iam; end if; end $$"))
    admin_url = make_url(PG_ADMIN_URL)
    owner = create_engine(admin_url.set(database=dbname), isolation_level="AUTOCOMMIT")
    with owner.connect() as c:
        raw = c.connection.driver_connection  # psycopg, without placeholder parsing (bootstrap has %rowtype)
        for sql in [BOOTSTRAP, *MIGRATIONS, BOOTSTRAP, LOCAL_ONLY]:
            raw.execute(sql.read_text())
        c.execute(text("alter role app_rw password 'local-only'"))  # cluster-wide: the same one migrator.local sets, or a later suite's app_rw is refused
    PG_OWNER["engine"] = owner
    svc = create_engine(admin_url.set(username="app_rw", password="local-only", database=dbname))

    from fastapi.testclient import TestClient

    from app import api as app_api
    from app.modules.identity import api as main

    monkeypatch.setattr(main, "engine", lambda: svc)
    monkeypatch.setattr("platform_common.db.engine", lambda: svc)
    main._factory.cache_clear()
    # Units of work (the /b/{id} and /me routes) keep their own factory; point it here too.
    from sqlalchemy.orm import sessionmaker

    from platform_common import uow as uow_mod

    uow_mod.set_session_factory(sessionmaker(bind=svc, expire_on_commit=False))
    _no_throttle(monkeypatch, app_api)
    yield TestClient(app_api.app), svc
    uow_mod.set_session_factory(None)
    main._factory.cache_clear()
    svc.dispose()
    owner.dispose()
    with admin.connect() as c:
        c.execute(text(f"drop database {dbname} with (force)"))
