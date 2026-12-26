"""Adds the first owner of the company's internal area (D-187). There is no admin yet who could, so this runs once, by
whoever holds the AWS account, through the migrator function (docs/RUNBOOK.md, "First owner of the team area"):

    aws lambda invoke --function-name distsaas-prod-migrator --cli-binary-format raw-in-base64-out \
      --payload '{"action": "add_first_owner", "email": "NAME@DOMAIN"}' /dev/stdout

It only opens an invitation for that email: the person then sets the account up on the team address, with a code sent
to that mailbox. It refuses an email a customer uses, and refuses to run once an owner exists; from then on the owner
adds people on the Team page. The email is an input and is never logged.

Locally: python -m migrator.staff postgresql://postgres:local-only@localhost:5432/saas NAME@DOMAIN
"""

import re
import sys
import uuid

import psycopg

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DAYS = 7
REFUSED = {
    "IDS02": "An owner account already exists. The owner adds people on the Team page.",
    "IDS03": "This email is already enrolled as a customer. Use a different one.",
    "IDS04": "This email is already on the team.",
}


def add_first_owner(conn, email: object) -> dict:
    """{"ok": True, ...}, or {"ok": False, "error": why}: a refusal is an answer, not a failed function."""
    email = email.strip().lower() if isinstance(email, str) else ""
    if len(email) > 254 or not EMAIL.match(email):
        return {"ok": False, "error": "Give one email address."}
    try:
        with conn.transaction():
            # The table is open to identity_auth alone, the master included (forced row security).
            conn.execute("set local role identity_auth")
            until = conn.execute(
                "select identity.staff_invite_first_owner(%s, %s, %s)", (uuid.uuid4(), email, DAYS)
            ).fetchone()[0]
    except psycopg.Error as e:
        if e.sqlstate in REFUSED:
            return {"ok": False, "error": REFUSED[e.sqlstate]}
        raise
    return {"ok": True, "invited_until": until.isoformat(), "next": "Open the team address, choose Set up your account."}


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: python -m migrator.staff <dsn> <email>")
    if "rds.amazonaws.com" in sys.argv[1]:
        sys.exit("refusing to run locally against RDS; invoke the migrator function instead")
    with psycopg.connect(sys.argv[1], autocommit=True) as local:
        print(add_first_owner(local, sys.argv[2]))
