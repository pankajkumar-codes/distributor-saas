"""The one-time command that adds the first owner of the team area (D-187)."""

import pytest

from migrator import handler as h
from migrator.handler import migrate
from migrator.staff import add_first_owner

from .test_migrate import conn, needs_pg  # noqa: F401  (conn is a fixture)


def open_invites(c):
    return c.execute(
        "select email, role from identity.staff_invites where accepted_at is null and revoked_at is null order by email"
    ).fetchall()


@needs_pg
def test_it_invites_one_owner_and_running_it_again_replaces_that(conn):  # noqa: F811
    c, root = conn
    migrate(c, root)
    assert add_first_owner(c, "  Typo@Example.com ")["ok"] is True
    assert open_invites(c) == [("typo@example.com", "owner")]
    assert add_first_owner(c, "owner@example.com")["ok"] is True
    assert open_invites(c) == [("owner@example.com", "owner")]


@needs_pg
def test_it_refuses_a_customers_email_and_a_second_owner(conn):  # noqa: F811
    c, root = conn
    migrate(c, root)
    c.execute("insert into identity.users (id, cognito_sub, email) values (gen_random_uuid(), 's1', 'asha@example.com')")
    refused = add_first_owner(c, "asha@example.com")
    assert refused == {"ok": False, "error": "This email is already enrolled as a customer. Use a different one."}
    c.execute(
        "insert into identity.users (id, cognito_sub, email, staff_role)"
        " values (gen_random_uuid(), 's2', 'owner@example.com', 'owner')"
    )
    assert add_first_owner(c, "other@example.com")["error"].startswith("An owner account already exists")
    assert open_invites(c) == []


@pytest.mark.parametrize("email", [None, "", "not-an-email", "a b@c.d", ["a@b.co"], "x" * 250 + "@a.co"])
def test_it_wants_an_email(email):
    assert add_first_owner(None, email)["ok"] is False


def test_an_unknown_action_is_refused_before_the_database_is_opened(monkeypatch):
    monkeypatch.setattr(h, "_master_connection", lambda: pytest.fail("opened the database"))
    with pytest.raises(ValueError):
        h.handler({"action": "something_else"}, None)
