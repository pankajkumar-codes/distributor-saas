"""refdata.value_on and friends on PostgreSQL, as app_rw and app_ro (LLD-0 §6.4, AC-11).

The database is built by migrator.local, which also loads the repository's refdata/
files. Skipped unless PG_ADMIN_URL points at a disposable server.
"""

import datetime as dt
import os
import re
import subprocess
import sys
import uuid
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.orm import Session

from app.modules.refdata import (
    RefdataMissing,
    RefdataUnconfirmed,
    first_valid_from,
    require_confirmed,
    state_name,
    value_on,
)
from app.modules.refdata import reader

PG_ADMIN_URL = os.environ.get("PG_ADMIN_URL")
pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")
MIGRATOR = Path(__file__).resolve().parents[6] / "migrator"
TODAY = dt.date(2026, 10, 26)


@pytest.fixture(scope="module")
def engines():
    dbname = f"t_{uuid.uuid4().hex[:10]}"
    admin_url = make_url(PG_ADMIN_URL)
    server = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with server.connect() as c:
        c.execute(text(f"create database {dbname}"))
    dsn = admin_url.set(drivername="postgresql", database=dbname).render_as_string(hide_password=False)
    subprocess.run([sys.executable, "-m", "migrator.local", dsn], cwd=MIGRATOR, check=True, capture_output=True)
    app_rw = create_engine(admin_url.set(username="app_rw", password="local-only", database=dbname))
    admin = create_engine(admin_url.set(database=dbname), isolation_level="AUTOCOMMIT")
    yield app_rw, admin
    app_rw.dispose()
    admin.dispose()
    with server.connect() as c:
        c.execute(text(f"drop database {dbname} with (force)"))


@pytest.fixture()
def tx(engines):
    reader._reset_cache()
    with Session(engines[0]) as s:
        yield s


def add_row(admin, key, value, type_, valid_from, valid_to=None, status="provisional", kind="product"):
    """As the migrator would: a row, then a loads row so containers see the change."""
    with admin.connect() as c:
        c.execute(
            text(
                "insert into refdata.values (key, value, type, kind, valid_from, valid_to, source_url, source_title,"
                " last_checked, status, loaded_from, confirmed_by, confirmed_on) values (:k, :v, :t, :kind, :f, :to,"
                " 'https://example.org', 'test', '2026-10-26', :s, 'test', :by, :on)"
            ),
            {"k": key, "v": value, "t": type_, "kind": kind, "f": valid_from, "to": valid_to, "s": status,
             "by": None if status == "provisional" else "test", "on": None if status == "provisional" else "2026-10-26"},
        )
        c.execute(
            text(
                "insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated, at)"
                " values (:i, 'test', '{}', 1, 0, 0, clock_timestamp())"
            ),
            {"i": uuid.uuid4()},
        )


def test_the_loaded_rows_read_as_their_types(tx):
    assert value_on(tx, "auth.code_ttl_minutes", TODAY) == 10
    assert value_on(tx, "identity.max_owned_businesses", TODAY) == 5
    assert value_on(tx, "filing.locked_return_treatment", TODAY) == "refuse"
    pattern = value_on(tx, "invoice.number.charset", TODAY)
    assert isinstance(pattern, re.Pattern) and pattern.fullmatch("INV/26-27/0001")
    assert not pattern.fullmatch("INV 1")


GOLIVE = dt.date(2026, 11, 28)


def test_the_ca_golive_answers_are_loaded_settled_ones_confirmed_and_judgements_provisional(tx):
    """D-124: a settled answer names who and when; a judgement stays provisional so C-16 still says a CA has not
    confirmed it. Finalize and live numbering were still off on that date; Pankaj turned them on from 2026-12-14
    (D-154, #690)."""
    assert value_on(tx, "filing.credit_note_locked_treatment", GOLIVE) == "roll_forward"
    require_confirmed(tx, "filing.credit_note_locked_treatment", GOLIVE)
    assert value_on(tx, "gstr1.b2cs_type_own", GOLIVE) == "OE"
    # #876: Table 7 marketplace rows are OE from Table 14's start (1 Jan 2024); before that the E row stays in force
    assert value_on(tx, "gstr1.b2cs_type_marketplace", dt.date(2023, 12, 31)) == "E"
    assert value_on(tx, "gstr1.b2cs_type_marketplace", dt.date(2026, 10, 31)) == "OE"
    require_confirmed(tx, "gstr1.b2cs_type_own", GOLIVE)
    assert value_on(tx, "imports.marketplace_b2b.place_of_supply", GOLIVE) == "ship_to_if_same_state_else_hold"
    require_confirmed(tx, "imports.marketplace_b2b.place_of_supply", GOLIVE)
    for on, threshold in ((dt.date(2024, 7, 31), "250000.00"), (GOLIVE, "100000.00")):  # rule 59(4)(a)(ii)
        assert value_on(tx, "gstr1.b2cl_threshold", on) == Decimal(threshold)
        require_confirmed(tx, "gstr1.b2cl_threshold", on)
    expected = {
        "filing.locked_return_treatment": "refuse",
        "filing.mp_credit_note_locked_treatment": "roll_forward",
        "filing.tax_diff_tolerance": Decimal("0.01"),
        "imports.cgst_sgst_max_diff": Decimal("0.01"),
        "gstr1.hsn_quantity_decimals": 2,
        "gstr1.b2cs_type_marketplace": "OE",  # #876: as in the seller's filed GSTR-1
        "imports.cashback_treatment": "hold_until_seller_confirms",
        "imports.flipkart_return_cancellation": "net_against_return",
        "invoice.inclusive_price_method": "back_calc_then_round_off_line",
        # gstr1_offline.allow_negative_b2cs is true from November 2026 (#860): see the test below.
        "sales.finalize.enabled": False,
        "sales.finalize.live": False,
    }
    for key, value in expected.items():
        assert value_on(tx, key, GOLIVE) == value, key
    for key in set(expected) - {"sales.finalize.enabled", "sales.finalize.live"}:
        with pytest.raises(RefdataUnconfirmed):
            require_confirmed(tx, key, GOLIVE)
    for key in ("sales.finalize.enabled", "sales.finalize.live"):
        assert value_on(tx, key, dt.date(2026, 12, 13)) is False, key
        assert value_on(tx, key, dt.date(2026, 12, 14)) is True, key


def test_the_marketplace_period_fields_are_loaded_and_confirmed_and_m4_is_closed(tx):
    """D-127 (issue #543): the date that puts a marketplace row in a return, by document date, never order date.
    Meesho's period fields were confirmed from the settled filing rules on 2026-12-27 (#858, D-200)."""
    day = dt.date(2026, 11, 28)
    for key, value in (("flipkart_sales_v1", "buyer_invoice_date"), ("flipkart_cashback_v1", "invoice_date"),
                       ("meesho_sales_v1", "manifest_date,order_date"), ("meesho_returns_v1", "cancel_return_date")):
        assert value_on(tx, f"imports.profile.{key}.period_field", day) == value
        require_confirmed(tx, f"imports.profile.{key}.period_field", day)
    for key in ("flipkart_sales_v1", "flipkart_cashback_v1", "meesho_sales_v1", "meesho_returns_v1"):
        assert "M-4" not in str(value_on(tx, f"imports.profile.{key}.open_ca_items", day)).split(",")
        assert value_on(tx, f"imports.profile.{key}.treatment_confirmed", day) is False  # not until the mappers exist


def test_no_row_on_the_date_raises_never_a_default(tx):
    with pytest.raises(RefdataMissing) as e:
        value_on(tx, "qrmp.option_window.start", TODAY)
    assert (e.value.key, e.value.found) == ("qrmp.option_window.start", 0)
    with pytest.raises(RefdataMissing):
        value_on(tx, "auth.code_ttl_minutes", dt.date(2026, 10, 23))  # before valid_from


def test_first_valid_from_tells_an_early_date_from_a_missing_key(tx):
    first = first_valid_from(tx, "auth.code_ttl_minutes")
    assert first is not None and first > dt.date(2026, 10, 23)  # the date above is before it
    value_on(tx, "auth.code_ttl_minutes", first)
    assert first_valid_from(tx, "no.such.key") is None


def test_a_new_load_is_seen_by_the_next_transaction_and_dates_pick_the_row(engines, tx):
    # Each request is one transaction, so ending it (tx.rollback()) is "the next request".
    _, admin = engines
    add_row(admin, "test.rate", "0.05", "decimal", "2026-01-01", "2026-11-01")
    assert value_on(tx, "test.rate", TODAY) == Decimal("0.05")
    tx.rollback()
    add_row(admin, "test.rate", "0.06", "decimal", "2026-11-01")
    assert value_on(tx, "test.rate", dt.date(2026, 10, 31)) == Decimal("0.05")
    assert value_on(tx, "test.rate", dt.date(2026, 11, 1)) == Decimal("0.06")
    tx.rollback()
    add_row(admin, "test.flag", "true", "boolean", "2026-01-01")
    assert value_on(tx, "test.flag", TODAY) is True


def test_the_load_id_is_asked_once_per_transaction(engines, tx):
    """#492: an invoice save read refdata ~26 times and asked for the load id each time. Now the first answer in a
    transaction stands until it ends, and the next transaction asks again."""
    _, admin = engines
    asked = []
    listen = lambda *a: asked.append(a[2]) if "refdata.loads" in a[2] else None  # noqa: E731
    from sqlalchemy import event

    event.listen(engines[0], "before_cursor_execute", listen)
    try:
        for _ in range(5):
            value_on(tx, "auth.code_ttl_minutes", TODAY)
        assert len(asked) == 1
        add_row(admin, "test.later", "1", "integer", "2026-01-01")
        with pytest.raises(RefdataMissing):
            value_on(tx, "test.later", TODAY)  # same transaction: the load it started with
        tx.rollback()
        assert value_on(tx, "test.later", TODAY) == 1  # next transaction: the new load
        assert len(asked) == 2
    finally:
        event.remove(engines[0], "before_cursor_execute", listen)


def test_require_confirmed_wants_the_right_party_for_the_kind(engines, tx):
    _, admin = engines
    with pytest.raises(RefdataUnconfirmed):
        require_confirmed(tx, "auth.code_ttl_minutes", TODAY)  # provisional
    add_row(admin, "test.product_ok", "1", "integer", "2026-01-01", status="po_confirmed")
    add_row(admin, "test.tax_ok", "1", "integer", "2026-01-01", status="ca_confirmed", kind="tax")
    tx.rollback()  # the next request sees the new load (#492)
    require_confirmed(tx, "test.product_ok", TODAY)
    require_confirmed(tx, "test.tax_ok", TODAY)


def test_state_name(tx):
    assert state_name(tx, "19", TODAY) == "West Bengal"
    assert state_name(tx, "96", TODAY) == "Other Country"
    assert state_name(tx, "25", TODAY) is None  # merged into 26; not for new entries
    assert state_name(tx, "XX", TODAY) is None


def test_on_must_be_a_date_not_a_datetime(tx):
    with pytest.raises(TypeError):
        value_on(tx, "auth.code_ttl_minutes", dt.datetime(2026, 10, 26, 12, 0))


def test_app_ro_reads_refdata_too(engines):
    reader._reset_cache()
    with Session(engines[0]) as s, s.begin():
        s.execute(text("set local role app_ro"))
        assert value_on(s, "auth.code_max_tries", TODAY) == 5


def test_a_negative_b2cs_row_is_allowed_from_november_2026_only(tx):
    """#860: a GSTR-1 filed for November 2026 holds a negative B2C Others row, so C-12 stops blocking from that month."""
    key = "gstr1_offline.allow_negative_b2cs"
    assert value_on(tx, key, dt.date(2026, 10, 31)) is False
    assert value_on(tx, key, dt.date(2026, 11, 30)) is True
