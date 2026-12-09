"""Due-date reminder emails (issue #616, D-143) on PostgreSQL as app_rw.

The demo business is a monthly filer in West Bengal from October 2026, so GSTR-1 for November is due on 11-12-2026
and GSTR-3B for October on 20-11-2026 (refdata/values/returns.yaml, D-106). Skipped unless PG_ADMIN_URL is set.
"""

import uuid
from datetime import date

import pytest
from sqlalchemy import text

from app.modules.filing import interface as filing
from app.modules.filing.periods import ensure_instances
from platform_common.mailer import FakeMailer
from platform_common.mail_templates import render

from .conftest import PG_ADMIN_URL, ctx, new_business, scalar, seed_member, user_id
from .test_periods_postgres import choose, lock

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")

ORIGIN = "https://app.example.test"


def switch(pg, on: bool):
    with pg.owner.connect() as c:
        c.execute(text("update refdata.values set value = :v where key = 'filing.due_reminders.enabled'"),
                  {"v": "true" if on else "false"})
        c.execute(text("insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)"
                       " values (:i, 'test', '{}', 0, 0, 1)"), {"i": uuid.uuid4()})


def run(on: date, mail=None):
    mail = mail if mail is not None else FakeMailer()
    return filing.run_due_reminders(mail, on, ORIGIN, "test-due"), mail


def email(pg, sub):
    return scalar(pg.owner, "select email from identity.users where cognito_sub = :s", s=sub)


@pytest.fixture()
def shop(pg):
    b = new_business(pg, "alice")
    choose(pg, b, "monthly")
    switch(pg, True)
    return pg, b


def test_off_reads_and_sends_nothing(pg):
    b = new_business(pg, "alice")
    choose(pg, b, "monthly")
    out, mail = run(date(2026, 12, 8))
    assert out == {"enabled": False}
    assert mail.sent == []


def test_due_soon_once_per_owner_and_return(shop):
    pg, b = shop
    out, mail = run(date(2026, 12, 8))
    assert out == {"enabled": True, "owners": 1, "sent": 1, "failed": 0}
    [(template, to, params)] = mail.sent
    assert (template, to) == ("return_due", email(pg, "alice"))
    assert params == {
        "business_name": "Test Traders",
        "form_name": "GSTR-1",
        "period_label": "Nov 2026",
        "when": "due in 3 days",
        "due_line": "is due on 11-12-2026",
        "link": f"{ORIGIN}/b/{b}/filing",
        "settings_link": f"{ORIGIN}/b/{b}/settings/reminders",
    }
    # The same day again, and the next day: this owner already has this reminder.
    assert run(date(2026, 12, 8))[1].sent == []
    again, mail = run(date(2026, 12, 10))
    assert again["sent"] == 0 and mail.sent == []


def test_overdue_once_then_old_returns_are_left_alone(shop):
    pg, b = shop
    out, mail = run(date(2026, 11, 21))  # GSTR-3B October was due yesterday; GSTR-1 October 10 days ago
    assert [(p["form_name"], p["period_label"], p["when"]) for _, _, p in mail.sent] == [("GSTR-3B", "Oct 2026", "overdue")]
    assert mail.sent[0][2]["due_line"] == "was due on 20-11-2026 and is not marked filed in Kartaa yet"
    assert run(date(2026, 11, 22))[1].sent == []
    # 12-12: GSTR-1 November is a day late (the "soon" email for it was never sent: that is fine, overdue still goes).
    late = run(date(2026, 12, 12))[1]
    assert [(p["form_name"], p["when"]) for _, _, p in late.sent] == [("GSTR-1", "overdue")]


def test_filed_return_gets_no_reminder(shop):
    pg, b = shop
    alice = user_id(pg.owner, "alice")
    with pg.app_rw.begin() as c:
        ctx(c, alice, b)
        instances = ensure_instances(c, "19AAPFU0939F1ZS", date(2026, 12, 8))
    nov_gstr1 = next(i for i in instances if i.form == "GSTR1" and i.period_start == date(2026, 11, 1))
    lock(pg, b, nov_gstr1.id)
    out, mail = run(date(2026, 12, 8))
    assert out["sent"] == 0 and mail.sent == []


def test_every_active_owner_gets_one_and_other_roles_none(shop):
    pg, b = shop
    seed_member(pg, b, "bob", "owner")
    seed_member(pg, b, "carol", "admin")
    seed_member(pg, b, "dan", "ca")
    out, mail = run(date(2026, 12, 9))
    assert out["owners"] == 2
    assert sorted(to for _, to, _ in mail.sent) == sorted([email(pg, "alice"), email(pg, "bob")])


def test_an_owner_who_turned_reminders_off_gets_none_and_others_still_do(shop):  # #622
    pg, b = shop
    seed_member(pg, b, "bob", "owner")
    with pg.owner.connect() as c:
        c.execute(text("update identity.users set due_reminders_off = true where cognito_sub = 'alice'"))
    out, mail = run(date(2026, 12, 9))
    assert out == {"enabled": True, "owners": 2, "sent": 1, "failed": 0}
    assert [to for _, to, _ in mail.sent] == [email(pg, "bob")]
    alice = user_id(pg.owner, "alice")
    assert scalar(pg.owner, "select count(*) from filing.due_reminders where user_id = :u", u=alice) == 0
    # Turned back on: alice gets the reminder she has not had yet, once.
    with pg.owner.connect() as c:
        c.execute(text("update identity.users set due_reminders_off = false where cognito_sub = 'alice'"))
    out, mail = run(date(2026, 12, 9))
    assert [to for _, to, _ in mail.sent] == [email(pg, "alice")]


def test_each_business_mails_its_own_owners_only(shop):
    pg, b = shop
    other = new_business(pg, "erin")  # no frequency chosen: no returns, so no email
    out, mail = run(date(2026, 12, 9))
    assert out == {"enabled": True, "owners": 2, "sent": 1, "failed": 0}
    [(_, to, params)] = mail.sent
    assert to == email(pg, "alice") and str(other) not in params["link"]
    # The rows are the business's own: erin, bound to her business, sees none of alice's.
    with pg.app_rw.begin() as c:
        ctx(c, user_id(pg.owner, "erin"), other)
        assert c.execute(text("select count(*) from filing.due_reminders")).scalar() == 0
    with pg.app_rw.begin() as c:
        ctx(c, user_id(pg.owner, "alice"), b)
        assert c.execute(text("select count(*) from filing.due_reminders")).scalar() == 1


def test_owner_list_is_ids_only_and_skips_closed_businesses(shop):
    pg, b = shop
    with pg.owner.connect() as c:
        cols = c.execute(text("select * from identity.auth_due_reminder_owners()")).keys()
        assert list(cols) == ["business_id", "user_id"]
        c.execute(text("update identity.businesses set status = 'closing' where id = :b"), {"b": b})
    out, mail = run(date(2026, 12, 8))
    assert out["owners"] == 0 and mail.sent == []


def test_rows_are_insert_only(shop):
    pg, b = shop
    run(date(2026, 12, 8))
    alice = user_id(pg.owner, "alice")
    with pytest.raises(Exception):
        with pg.app_rw.begin() as c:
            ctx(c, alice, b)
            c.execute(text("delete from filing.due_reminders"))


def test_template_reads_as_one_message():
    subject, body = render("return_due", {
        "business_name": "Test Traders", "form_name": "GSTR-1", "period_label": "Nov 2026", "when": "due in 3 days",
        "due_line": "is due on 11-12-2026", "link": "https://app.example.test/b/x/filing",
        "settings_link": "https://app.example.test/b/x/settings/reminders",
    })
    assert subject == "GSTR-1 for Nov 2026 is due in 3 days"
    # The plain-text part (#676 adds a heading above and the shared footer below).
    assert body.startswith("GSTR-1 for Nov 2026 is due in 3 days\n\nTest Traders: GSTR-1 for Nov 2026 is due on 11-12-2026.\n\n")
    assert "https://app.example.test/b/x/filing" in body and "Mark it filed in Kartaa" in body
    assert "Settings > Email reminders: https://app.example.test/b/x/settings/reminders" in body  # #622
    assert body.rstrip().endswith("You got this email because you own Test Traders in Kartaa.")


@pytest.mark.parametrize(("due", "today", "kind"), [
    (date(2026, 12, 11), date(2026, 12, 7), None),
    (date(2026, 12, 11), date(2026, 12, 8), "soon"),
    (date(2026, 12, 11), date(2026, 12, 11), "soon"),
    (date(2026, 12, 11), date(2026, 12, 12), "overdue"),
    (date(2026, 12, 11), date(2026, 12, 18), "overdue"),
    (date(2026, 12, 11), date(2026, 12, 19), None),
    (None, date(2026, 12, 11), None),
])
def test_kind_on(due, today, kind):
    from app.modules.filing.reminders import kind_on

    assert kind_on(due, today) == kind
