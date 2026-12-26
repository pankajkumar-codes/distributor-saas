"""Counting for the team metrics dashboards (service/metrics.py): no database."""

import uuid
from datetime import UTC, date, datetime

from app.modules.identity.service import metrics as m

START, END = date(2026, 12, 1), date(2026, 12, 31)


def row(**kw):
    base = dict(
        user_id=uuid.uuid4(), business_id=uuid.uuid4(), business_name="B", kind="both", email=None,
        signed_up_at=datetime(2026, 12, 5, tzinfo=UTC), business_created_at=datetime(2026, 12, 5, tzinfo=UTC),
        last_active_at=None, markets=(), channels=(), active_days=(), invoices=0, returns_prepared=0,
        first_value_at=None, first_prepared_at=None, first_filed_at=None,
    )
    base.update(kw)
    return m.Row(**base)


def test_previous_is_the_same_length_just_before():
    assert m.previous(START, END) == (date(2026, 11, 1), START)


def test_a_person_with_two_businesses_counts_once_and_the_india_date_decides():
    person = uuid.uuid4()
    rows = [
        row(user_id=person, active_days=(date(2026, 12, 2),)),
        row(user_id=person, active_days=(date(2026, 12, 2),)),
        # 30 Nov 20:00 UTC is 1 Dec 01:30 in India: inside the range
        row(business_id=None, kind="no_business", signed_up_at=datetime(2026, 11, 30, 20, 0, tzinfo=UTC)),
    ]
    assert m.value(rows, "active_people", START, END) == 1
    assert m.value(rows, "active_businesses", START, END) == 2
    assert m.value(rows, "new_signups", START, END) == 2
    assert m.daily(rows, START, END)[1] == (date(2026, 12, 2), 2)


def test_invoice_and_return_numbers_add_up_and_their_lists_hold_the_businesses():
    rows = [row(invoices=3), row(invoices=2, returns_prepared=1), row()]
    assert m.value(rows, "invoices", START, END) == 5
    assert len(m.members(rows, "invoices", START, END)) == 2
    assert m.value(rows, "returns_prepared", START, END) == 1


def test_filters():
    rows = [
        row(kind="gst", markets=("meesho",), channels=("installed",)),
        row(kind="both", signed_up_at=datetime(2026, 10, 1, tzinfo=UTC)),
    ]
    assert len(m.keep(rows, m.Filters(group="gst"))) == 1
    assert len(m.keep(rows, m.Filters(market="meesho", device="installed"))) == 1
    assert len(m.keep(rows, m.Filters(cohort="2026-10"))) == 1
    assert len(m.keep(rows, m.Filters(device="android_app"))) == 0
