"""Payments received, money owed and the UPI QR (#599, docs/PAYMENTS.md acceptance criteria 1-9).

Made-up data. Skipped unless PG_ADMIN_URL points at a disposable server.
"""

import threading
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text

from .conftest import PG_ADMIN_URL, as_user, ctx, user_id
from .test_cancel_postgres import MISTAKE, cancel
from .test_credit_notes_postgres import invoice, note, state
from .test_debit_notes_postgres import by_value, debit
from .test_finalize_postgres import fin, ready_draft, shop, switch  # noqa: F401

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")


def payments_switch(pg, on: bool):
    with pg.owner.connect() as c:
        c.execute(text("update refdata.values set value = :v where key = 'payments.enabled'"),
                  {"v": "true" if on else "false"})
        c.execute(text("insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)"
                       " values (:i, 'test', '{}', 0, 0, 1)"), {"i": uuid.uuid4()})


def pay(pg, biz, doc_id, amount, sub="alice", key=None, **extra):
    body = {"amount": amount, "mode": "upi", **extra}
    return pg.client.post(f"/api/v1/b/{biz}/documents/{doc_id}/payments", json=body,
                          headers={**as_user(sub), "Idempotency-Key": key or uuid.uuid4().hex})


def money(pg, biz, doc_id, sub="alice"):
    return pg.client.get(f"/api/v1/b/{biz}/documents/{doc_id}/payments", headers=as_user(sub))


def remove(pg, biz, payment_id, reason="Entered twice", sub="alice", key=None):
    return pg.client.post(f"/api/v1/b/{biz}/payments/{payment_id}/remove", json={"reason": reason},
                          headers={**as_user(sub), "Idempotency-Key": key or uuid.uuid4().hex})


@pytest.fixture()
def on(shop):  # noqa: F811
    pg, biz, other = shop
    switch(pg, True)
    payments_switch(pg, True)
    return pg, biz, other


def test_with_the_switch_off_everything_is_hidden_and_finalize_is_unchanged(shop):  # noqa: F811
    """AC1: every route is a 404, settings say enabled false, the list has no status and the snapshot has no upi."""
    pg, biz, _ = shop
    switch(pg, True)
    payments_switch(pg, True)
    s = pg.client.get(f"/api/v1/b/{biz}/payments/settings", headers=as_user("alice")).json()
    r = pg.client.put(f"/api/v1/b/{biz}/payments/settings", json={"upi_id": "shop@okhdfc", "upi_name": "Shop",
                                                                   "version": s["version"]}, headers=as_user("alice"))
    assert r.status_code == 200, r.text
    assert bank(pg, biz).status_code == 200
    payments_switch(pg, False)
    inv = invoice(pg, biz, qty="1", price="100")
    h = as_user("alice")
    assert bank(pg, biz, version=1).status_code == 404 and unbank(pg, biz, 1).status_code == 404
    assert pg.client.get(f"/api/v1/b/{biz}/payments/settings", headers=h).json() == {
        "enabled": False, "upi_id": None, "upi_name": None, "version": None, "bank_accounts": None}
    assert pg.client.put(f"/api/v1/b/{biz}/payments/settings", json={"version": 1}, headers=h).status_code == 404
    assert money(pg, biz, inv["id"]).status_code == 404
    assert pay(pg, biz, inv["id"], "1.00").status_code == 404
    assert remove(pg, biz, uuid.uuid4()).status_code == 404
    assert pg.client.get(f"/api/v1/b/{biz}/receivables", headers=h).status_code == 404
    assert pg.client.get(f"/api/v1/b/{biz}/receivables/invoices?cash=true", headers=h).status_code == 404
    docs = pg.client.get(f"/api/v1/b/{biz}/documents", headers=h).json()["documents"]
    assert [d["payment_status"] for d in docs] == [None]
    with pg.owner.connect() as c:
        snap = c.execute(text("select print from sales.documents where id = :d"), {"d": inv["id"]}).scalar()
    assert "upi" not in snap and "banks" not in snap


def test_part_paid_then_paid_and_never_more_than_due(on):
    """AC2, written by a billing user. 118.00 = 100 + 18% GST."""
    pg, biz, _ = on
    inv = invoice(pg, biz, qty="1", price="100")
    assert inv["doc_total"] == "118.00"
    first = pay(pg, biz, inv["id"], "40.00", sub="bill", reference="UTR 123", note="first part")
    assert first.status_code == 201, first.text
    assert first.json()["status"] == "part_paid" and first.json()["balance"] == "78.00"
    second = pay(pg, biz, inv["id"], "78", sub="bill", mode="cash")
    assert second.status_code == 201 and second.json()["status"] == "paid" and second.json()["balance"] == "0.00"
    r = pay(pg, biz, inv["id"], "0.01")
    assert r.status_code == 409 and r.json()["error"]["code"] == "more_than_due"
    got = money(pg, biz, inv["id"]).json()
    assert got["received"] == "118.00" and [p["amount"] for p in got["payments"]] == ["78.00", "40.00"]  # newest first
    assert {p["mode_label"] for p in got["payments"]} == {"UPI", "Cash"}
    docs = pg.client.get(f"/api/v1/b/{biz}/documents", headers=as_user("alice")).json()["documents"]
    assert docs[0]["payment_status"] == "paid"
    with pg.owner.connect() as c:
        actions = c.execute(text("select action from platform.audit_log where target_id = :d and action like 'payment.%'"),
                            {"d": inv["id"]}).scalars().all()
    assert actions == ["payment.recorded", "payment.recorded"]


@pytest.mark.parametrize("amount, code", [("0", "amount_invalid"), ("-5", "amount_invalid"), ("1.234", "amount_invalid"),
                                          ("abc", "amount_invalid"), ("1e3", "amount_invalid")])
def test_bad_amounts_are_refused(on, amount, code):
    pg, biz, _ = on
    inv = invoice(pg, biz, qty="1", price="100")
    r = pay(pg, biz, inv["id"], amount)
    assert r.status_code == 422 and r.json()["error"]["code"] == code, r.text


def test_a_json_number_and_bad_dates_are_refused(on):
    pg, biz, _ = on
    inv = invoice(pg, biz, qty="1", price="100")
    r = pg.client.post(f"/api/v1/b/{biz}/documents/{inv['id']}/payments", json={"amount": 10, "mode": "cash"},
                       headers={**as_user("alice"), "Idempotency-Key": "x1"})
    assert r.status_code == 422
    tomorrow = (date.fromisoformat(inv["doc_date"]) + timedelta(days=400)).isoformat()
    r = pay(pg, biz, inv["id"], "1.00", received_on=tomorrow)
    assert r.status_code == 422 and r.json()["error"]["code"] == "received_on_future"
    before = (date.fromisoformat(inv["doc_date"]) - timedelta(days=1)).isoformat()
    r = pay(pg, biz, inv["id"], "1.00", received_on=before)
    assert r.status_code == 422 and r.json()["error"]["code"] == "received_on_before_invoice"
    r = pay(pg, biz, inv["id"], "1.00", mode="barter")
    assert r.status_code == 422


def test_credit_and_debit_notes_change_the_balance_and_take_no_payment(on):
    """AC3: a credit note lowers what is due, a debit note raises it; a note itself takes no payment (P-1)."""
    pg, biz, _ = on
    inv = invoice(pg, biz, qty="1", price="100")
    line = state(pg, biz, inv["id"]).json()["lines"][0]["original_line_id"]
    cn = note(pg, biz, inv["id"], {"reason": "value_too_high", "lines": [{"original_line_id": line, "taxable": "20"}]})
    assert cn.status_code == 201, cn.text
    got = money(pg, biz, inv["id"]).json()
    assert got["credited"] == "23.60" and got["balance"] == "94.40"
    dn = debit(pg, biz, inv["id"], by_value(line, "10"))
    assert dn.status_code == 201, dn.text
    got = money(pg, biz, inv["id"]).json()
    assert got["debited"] == "11.80" and got["balance"] == "106.20" and got["status"] == "unpaid"
    assert money(pg, biz, cn.json()["id"]).status_code == 404
    assert pay(pg, biz, dn.json()["id"], "1.00").status_code == 404


def test_removing_needs_a_reason_keeps_both_rows_and_happens_once(on):
    """AC4."""
    pg, biz, _ = on
    inv = invoice(pg, biz, qty="1", price="100")
    p = pay(pg, biz, inv["id"], "118.00").json()["payments"][0]
    r = remove(pg, biz, p["id"], reason="  ")
    assert r.status_code == 422 and r.json()["error"]["code"] == "reason_required"
    r = remove(pg, biz, p["id"], sub="cathy")
    assert r.status_code == 404  # the CA reads, never removes
    r = remove(pg, biz, p["id"])
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["balance"] == "118.00" and got["status"] == "unpaid"
    assert got["payments"][0]["removed"] is True and got["payments"][0]["removed_reason"] == "Entered twice"
    again = remove(pg, biz, p["id"])
    assert again.status_code == 409 and again.json()["error"]["code"] == "already_removed"
    with pg.owner.connect() as c:
        assert c.execute(text("select count(*) from sales.payments")).scalar() == 1
        assert c.execute(text("select count(*) from sales.payment_removals")).scalar() == 1
        with pytest.raises(Exception, match="insert-only"):
            c.execute(text("update sales.payments set amount = 1"))
        with pytest.raises(Exception, match="insert-only"):
            c.execute(text("delete from sales.payment_removals"))


def test_the_same_key_records_one_payment(on):
    """AC5."""
    pg, biz, _ = on
    inv = invoice(pg, biz, qty="1", price="100")
    a = pay(pg, biz, inv["id"], "10.00", key="same")
    b = pay(pg, biz, inv["id"], "10.00", key="same")
    assert a.status_code == b.status_code == 201 and a.json() == b.json()
    assert money(pg, biz, inv["id"]).json()["received"] == "10.00"


def test_two_payments_at_once_never_take_more_than_due(on):
    """P-3 under a race: both 60.00 on a 118.00 invoice; the invoice lock lets one in, the other is more_than_due."""
    pg, biz, _ = on
    inv = invoice(pg, biz, qty="1", price="100")
    out = []
    ts = [threading.Thread(target=lambda: out.append(pay(pg, biz, inv["id"], "60.00"))) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sorted(r.status_code for r in out) == [201, 409], [r.text for r in out]
    assert next(r for r in out if r.status_code == 409).json()["error"]["code"] == "more_than_due"
    assert money(pg, biz, inv["id"]).json()["received"] == "60.00"


def test_the_same_key_removes_once(on):
    """A retried remove with the same key gives the same answer and writes one removal row."""
    pg, biz, _ = on
    inv = invoice(pg, biz, qty="1", price="100")
    p = pay(pg, biz, inv["id"], "18.00").json()["payments"][0]
    a = remove(pg, biz, p["id"], key="rm-same")
    b = remove(pg, biz, p["id"], key="rm-same")
    assert a.status_code == b.status_code == 200 and a.json() == b.json()
    with pg.owner.connect() as c:
        assert c.execute(text("select count(*) from sales.payment_removals")).scalar() == 1


def test_row_level_security_hides_another_business_rows(on):
    """Straight at the database as app_rw: business B sees none of A's payments, removals or UPI settings, and can't
    write a row in A's name."""
    pg, biz, other = on
    inv = invoice(pg, biz, qty="1", price="100")
    p = pay(pg, biz, inv["id"], "18.00").json()["payments"][0]
    assert remove(pg, biz, p["id"]).status_code == 200
    s = pg.client.get(f"/api/v1/b/{biz}/payments/settings", headers=as_user("alice")).json()
    r = pg.client.put(f"/api/v1/b/{biz}/payments/settings", json={"upi_id": "shop@okhdfc", "upi_name": "Shop",
                                                                   "version": s["version"]}, headers=as_user("alice"))
    assert r.status_code == 200, r.text
    with pg.app_rw.connect() as c, c.begin():
        ctx(c, user_id(pg.owner, "alice"), tenant=biz)
        for table in ("payments", "payment_removals", "payment_settings"):
            assert c.execute(text(f"select count(*) from sales.{table}")).scalar() == 1, table
    with pg.app_rw.connect() as c, c.begin():
        ctx(c, user_id(pg.owner, "bob"), tenant=other)
        for table in ("payments", "payment_removals", "payment_settings"):
            assert c.execute(text(f"select count(*) from sales.{table}")).scalar() == 0, table
    with pg.app_rw.connect() as c, c.begin(), pytest.raises(Exception, match="row-level security"):
        ctx(c, user_id(pg.owner, "bob"), tenant=other)
        c.execute(text("insert into sales.payment_settings (business_id, upi_id, upi_name, version, updated_by)"
                       " values (:b, 'x@okhdfc', 'X', 0, :u)"), {"b": biz, "u": user_id(pg.owner, "bob")})


def test_roles_and_other_businesses(on):
    """AC6: the CA reads but can't record; another business sees nothing; admin and billing record."""
    pg, biz, other = on
    inv = invoice(pg, biz, qty="1", price="100")
    assert money(pg, biz, inv["id"], sub="cathy").status_code == 200
    assert pg.client.get(f"/api/v1/b/{biz}/receivables", headers=as_user("cathy")).status_code == 200
    assert pay(pg, biz, inv["id"], "1.00", sub="cathy").status_code == 404
    assert money(pg, other, inv["id"], sub="bob").status_code == 404
    assert pay(pg, other, inv["id"], "1.00", sub="bob").status_code == 404
    assert money(pg, biz, inv["id"], sub="bob").status_code == 404  # bob is not a member of biz
    p = pay(pg, biz, inv["id"], "1.00", sub="adam").json()["payments"][0]
    assert remove(pg, other, p["id"], sub="bob").status_code == 404
    rows = pg.client.get(f"/api/v1/b/{other}/receivables", headers=as_user("bob")).json()
    assert rows["customers"] == [] and rows["total"] == "0.00"
    s = pg.client.get(f"/api/v1/b/{biz}/payments/settings", headers=as_user("bill")).json()
    r = pg.client.put(f"/api/v1/b/{biz}/payments/settings", json={"upi_id": "a@okhdfc", "upi_name": "A",
                                                                   "version": s["version"]}, headers=as_user("bill"))
    assert r.status_code == 404  # billing doesn't change settings


def test_a_cancelled_invoice_takes_no_payment_and_one_with_payments_cannot_be_cancelled(on):
    """AC7, P-5."""
    pg, biz, _ = on
    inv = invoice(pg, biz, qty="1", price="100")
    p = pay(pg, biz, inv["id"], "5.00").json()["payments"][0]
    r = cancel(pg, biz, inv["id"], MISTAKE)
    assert r.status_code == 409 and r.json()["error"]["code"] == "has_payments", r.text
    assert remove(pg, biz, p["id"]).status_code == 200
    assert cancel(pg, biz, inv["id"], MISTAKE).status_code == 200
    r = pay(pg, biz, inv["id"], "1.00")
    assert r.status_code == 409 and r.json()["error"]["code"] == "invoice_cancelled"
    got = money(pg, biz, inv["id"]).json()
    assert got["status"] == "cancelled" and got["balance"] == "0.00"


def test_money_owed_by_customer_with_age_buckets(on):
    """AC8: open balances only, most overdue first, the right buckets; paid and cancelled invoices drop out."""
    from app import api as app_api
    from platform_common.clock import IST, FrozenClock, get_clock

    pg, biz, _ = on
    old = invoice(pg, biz, qty="1", price="100")  # its own customer
    newer = invoice(pg, biz, qty="2", price="100")  # another customer
    paid = invoice(pg, biz, qty="1", price="10")
    assert pay(pg, biz, paid["id"], "11.80").status_code == 201
    assert pay(pg, biz, newer["id"], "36.00").status_code == 201
    doc_day = date.fromisoformat(old["doc_date"])
    later = doc_day + timedelta(days=45)
    app_api.app.dependency_overrides[get_clock] = lambda: FrozenClock(datetime(later.year, later.month, later.day,
                                                                                12, 0, tzinfo=IST))
    r = pg.client.get(f"/api/v1/b/{biz}/receivables", headers=as_user("alice"))
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["total"] == "318.00" and got["overdue"] == "318.00" and got["open_invoices"] == 2
    assert got["buckets"] == {"not_due": "0.00", "d1_30": "0.00", "d31_60": "318.00", "d61_90": "0.00",
                              "d90_plus": "0.00"}
    assert [c["owed"] for c in got["customers"]] == ["200.00", "118.00"]  # same days late: the bigger first
    assert all(c["oldest_overdue_days"] == 45 and c["open_invoices"] == 1 for c in got["customers"])
    cid = got["customers"][0]["customer_id"]
    r = pg.client.get(f"/api/v1/b/{biz}/receivables/invoices", params={"customer_id": cid}, headers=as_user("alice"))
    assert r.status_code == 200, r.text
    one = r.json()
    assert one["owed"] == "200.00" and one["name"] == "Sharma Stores"
    assert [(i["doc_number"], i["received"], i["balance"], i["overdue_days"]) for i in one["invoices"]] == [
        (newer["doc_number"], "36.00", "200.00", 45)]
    docs = pg.client.get(f"/api/v1/b/{biz}/documents", headers=as_user("alice")).json()["documents"]
    assert {d["doc_number"]: d["payment_status"] for d in docs} == {
        old["doc_number"]: "overdue", newer["doc_number"]: "overdue", paid["doc_number"]: "paid"}
    cash = pg.client.get(f"/api/v1/b/{biz}/receivables/invoices", params={"cash": "true"}, headers=as_user("alice"))
    assert cash.status_code == 200 and cash.json()["invoices"] == []
    assert pg.client.get(f"/api/v1/b/{biz}/receivables/invoices", headers=as_user("alice")).status_code == 404
    stranger = pg.client.get(f"/api/v1/b/{biz}/receivables/invoices", params={"customer_id": str(uuid.uuid4())},
                             headers=as_user("alice"))
    assert stranger.status_code == 404


def test_issued_invoices_sort_by_every_column_and_payment_order_matches_the_status_shown(on):  # #796
    """The database's order for Payment must agree with the status worked out for each row, before and after the due
    date; a credit note shows a minus total and no payment status."""
    from app import api as app_api
    from platform_common.clock import IST, FrozenClock, get_clock

    pg, biz, other = on
    docs = [invoice(pg, biz, qty="1", price=p) for p in ("100", "20", "300", "9")]
    assert pay(pg, biz, docs[1]["id"], "23.60").status_code == 201  # paid
    assert pay(pg, biz, docs[2]["id"], "1.00").status_code == 201  # part paid
    assert cancel(pg, biz, docs[3]["id"], MISTAKE).status_code == 200
    line = state(pg, biz, docs[0]["id"]).json()["lines"][0]["original_line_id"]
    credited = note(pg, biz, docs[0]["id"], {**by_value(line, "10.00"), "reason": "discount"})
    assert credited.status_code in (200, 201), credited.text
    assert fin(pg, other, ready_draft(pg, other, sub="bob"), sub="bob").status_code == 200  # never in Alice's list

    def rows(sort=None):
        r = pg.client.get(f"/api/v1/b/{biz}/documents", params={"sort": sort} if sort else {}, headers=as_user("alice"))
        assert r.status_code == 200, r.text
        return r.json()["documents"]

    signed = [Decimal(d["doc_total"]) * (-1 if d["kind"] == "credit_note" else 1) for d in rows("total")]
    assert signed == sorted(signed) and signed[0] < 0 and len(signed) == len(rows()) == 5
    assert [d["id"] for d in rows("-total")][0] == docs[2]["id"]
    numbers = [d["doc_number"].lower() for d in rows("number")]
    assert numbers == sorted(numbers) and [d["doc_number"].lower() for d in rows("-number")] == numbers[::-1]
    assert [d["doc_date"] for d in rows("-date")] == sorted((d["doc_date"] for d in rows()), reverse=True)
    buyers = [d["counterparty_name"].lower() for d in rows("buyer")]
    assert buyers == sorted(buyers)

    rank = {"overdue": 1, "unpaid": 2, "part_paid": 3, "overpaid": 4, "paid": 5}

    def shown(sort):
        return [rank.get(d["payment_status"], 9) for d in rows(sort)]

    assert shown("payment") == [2, 3, 5, 9, 9]
    assert shown("-payment") == [5, 3, 2, 9, 9]
    later = date.fromisoformat(docs[0]["doc_date"]) + timedelta(days=200)
    app_api.app.dependency_overrides[get_clock] = lambda: FrozenClock(datetime(later.year, later.month, later.day,
                                                                                12, 0, tzinfo=IST))
    assert shown("payment") == [1, 1, 5, 9, 9]


def test_money_owed_pages_and_sorts_while_the_totals_cover_everyone(on):  # #796
    pg, biz, _ = on
    for price in ("100", "300", "200"):  # each invoice has its own customer
        invoice(pg, biz, qty="1", price=price)

    def owed(**params):
        r = pg.client.get(f"/api/v1/b/{biz}/receivables", params=params, headers=as_user("alice"))
        assert r.status_code == 200, r.text
        return r.json()

    every = owed()
    assert [c["owed"] for c in every["customers"]] == ["354.00", "236.00", "118.00"]
    assert (every["customer_count"], every["has_more"]) == (3, False)
    assert [c["owed"] for c in owed(sort="owed")["customers"]] == ["118.00", "236.00", "354.00"]
    second = owed(sort="owed", limit=2, offset=2)
    assert [c["owed"] for c in second["customers"]] == ["354.00"]
    assert (second["customer_count"], second["has_more"], owed(limit=2)["has_more"]) == (3, False, True)
    for k in ("total", "overdue", "open_invoices", "overdue_invoices", "buckets"):
        assert second[k] == every[k]  # never the page alone
    for key in ("customer", "open_invoices", "overdue"):  # all equal here: the usual order stays, both ways
        for sort in (key, f"-{key}"):
            assert [c["owed"] for c in owed(sort=sort)["customers"]] == ["354.00", "236.00", "118.00"]
    r = pg.client.get(f"/api/v1/b/{biz}/receivables", params={"sort": "gstin"}, headers=as_user("alice"))
    assert r.status_code == 422


def test_upi_settings_are_checked_and_new_invoices_carry_the_qr(on):
    """AC9, U-1 to U-3: the UPI ID is copied at finalize; the PDF input has the block and QR; notes and cancelled
    invoices don't; an invoice issued before the UPI ID was saved never gets one."""
    from app.modules.sales import document_pdf

    pg, biz, _ = on
    h = as_user("alice")
    before = invoice(pg, biz, qty="1", price="100")
    s = pg.client.get(f"/api/v1/b/{biz}/payments/settings", headers=h).json()
    assert s == {"enabled": True, "upi_id": None, "upi_name": None, "version": 0, "bank_accounts": []}
    for body, code in (({"upi_id": "not-a-upi", "upi_name": "X"}, "upi_id_invalid"),
                       ({"upi_id": "shop@okhdfc"}, "upi_name_required")):
        r = pg.client.put(f"/api/v1/b/{biz}/payments/settings", json={**body, "version": 0}, headers=h)
        assert r.status_code == 422 and r.json()["error"]["code"] == code, r.text
    r = pg.client.put(f"/api/v1/b/{biz}/payments/settings",
                      json={"upi_id": "shop@okhdfc", "upi_name": "Test Shop", "version": 0}, headers=h)
    assert r.status_code == 200 and r.json()["version"] == 1, r.text
    stale = pg.client.put(f"/api/v1/b/{biz}/payments/settings",
                          json={"upi_id": "shop@okhdfc", "upi_name": "Test Shop", "version": 0}, headers=h)
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "stale_record"
    after = invoice(pg, biz, qty="1", price="100")
    biz_id = uuid.UUID(str(biz))
    with pg.owner.connect() as c:
        assert "upi" not in document_pdf.build(c, biz_id, uuid.UUID(before["id"]))
        out = document_pdf.build(c, biz_id, uuid.UUID(after["id"]))
    upi = out["upi"]
    assert upi["id"] == "shop@okhdfc" and upi["name"] == "Test Shop" and upi["amount"] == "118.00"
    assert upi["reference"] == after["doc_number"] and len(upi["qr"]) >= 21
    assert all(len(row) == len(upi["qr"]) and set(row) <= {"0", "1"} for row in upi["qr"])
    assert document_pdf.upi_link("shop@okhdfc", "Test Shop", "118.00", "PR-0002") == (
        "upi://pay?pa=shop@okhdfc&pn=Test%20Shop&am=118.00&cu=INR&tn=PR-0002")
    line = state(pg, biz, after["id"]).json()["lines"][0]["original_line_id"]
    cn = note(pg, biz, after["id"], {"reason": "value_too_high", "lines": [{"original_line_id": line, "taxable": "1"}]})
    gone = invoice(pg, biz, qty="1", price="100")
    assert cancel(pg, biz, gone["id"], MISTAKE).status_code == 200
    with pg.owner.connect() as c:
        assert "upi" not in document_pdf.build(c, biz_id, uuid.UUID(cn.json()["id"]))
        assert "upi" not in document_pdf.build(c, biz_id, uuid.UUID(gone["id"]))
    r = pg.client.put(f"/api/v1/b/{biz}/payments/settings", json={"upi_id": "", "upi_name": "", "version": 1},
                      headers=h)
    assert r.status_code == 200 and r.json()["upi_id"] is None


# --- bank details on the invoice (#990) ---------------------------------------------------------------------------------

BANK = {"account_name": "Test Shop", "account_number": "0012 3456-7890", "ifsc": "abcd0123456", "bank_name": "Test Bank"}
SAVED = {**BANK, "account_number": "001234567890", "ifsc": "ABCD0123456"}


def bank(pg, biz, *, sub="alice", position=1, **over):
    return pg.client.put(f"/api/v1/b/{biz}/payments/bank-accounts/{position}", json={**BANK, "version": 0, **over},
                         headers=as_user(sub))


def unbank(pg, biz, version, *, sub="alice"):
    return pg.client.delete(f"/api/v1/b/{biz}/payments/bank-accounts/1", params={"version": version}, headers=as_user(sub))


def pdf_input(pg, biz, document_id):
    from app.modules.sales import document_pdf

    with pg.owner.connect() as c:
        return document_pdf.build(c, uuid.UUID(str(biz)), uuid.UUID(document_id))


def test_bank_details_print_on_invoices_issued_after_they_are_saved(on):
    """Copied at finalize like the UPI ID and without needing one; an issued invoice never changes; notes and cancelled
    invoices print none; the numbers are tidied and kept out of the audit log."""
    pg, biz, _ = on
    before = invoice(pg, biz, qty="1", price="100")
    r = bank(pg, biz)
    assert r.status_code == 200, r.text
    assert r.json()["bank_accounts"] == [{**SAVED, "position": 1, "branch": None, "account_type": None, "version": 1}]
    assert r.json()["upi_id"] is None
    after = invoice(pg, biz, qty="1", price="100")
    assert "banks" not in pdf_input(pg, biz, before["id"])
    out = pdf_input(pg, biz, after["id"])
    assert out["banks"] == [SAVED] and "upi" not in out

    r = bank(pg, biz, version=1, branch=" Park  Street ", account_type="cash_credit", account_number="99999999999")
    assert r.status_code == 200 and r.json()["bank_accounts"][0]["version"] == 2, r.text
    assert pdf_input(pg, biz, after["id"])["banks"] == [SAVED]
    both = pg.client.put(f"/api/v1/b/{biz}/payments/settings", headers=as_user("alice"),
                         json={"upi_id": "shop@okhdfc", "upi_name": "Test Shop", "version": 0})
    assert both.json()["bank_accounts"][0]["branch"] == "Park Street", both.text  # saving the UPI ID keeps them
    third = invoice(pg, biz, qty="1", price="100")
    out = pdf_input(pg, biz, third["id"])
    assert out["banks"] == [{**SAVED, "account_number": "99999999999", "branch": "Park Street",
                             "account_type": "Cash credit"}] and out["upi"]["id"] == "shop@okhdfc"

    line = state(pg, biz, third["id"]).json()["lines"][0]["original_line_id"]
    cn = note(pg, biz, third["id"], {"reason": "value_too_high", "lines": [{"original_line_id": line, "taxable": "1"}]})
    assert "banks" not in pdf_input(pg, biz, cn.json()["id"])
    gone = invoice(pg, biz, qty="1", price="100")
    assert cancel(pg, biz, gone["id"], MISTAKE).status_code == 200
    assert "banks" not in pdf_input(pg, biz, gone["id"])

    r = unbank(pg, biz, 2)
    assert r.status_code == 200 and r.json()["bank_accounts"] == [] and r.json()["upi_id"] == "shop@okhdfc", r.text
    assert "banks" not in pdf_input(pg, biz, invoice(pg, biz, qty="1", price="100")["id"])
    assert pdf_input(pg, biz, after["id"])["banks"] == [SAVED]
    with pg.owner.connect() as c:
        rows = c.execute(text("select action, data::text from platform.audit_log where action like 'payments.bank%'"
                              " order by at")).all()
    assert [x.action for x in rows] == ["payments.bank_account_saved"] * 2 + ["payments.bank_account_removed"]
    assert not any("001234567890" in (x.data or "") or "99999999999" in (x.data or "") for x in rows)


@pytest.mark.parametrize("over, field", [
    ({"account_name": " "}, "account_name"), ({"bank_name": ""}, "bank_name"), ({"account_number": "12"}, "account_number"),
    ({"account_number": "12345<678"}, "account_number"), ({"account_number": "1" * 36}, "account_number"),
    ({"ifsc": "ABCD1123456"}, "ifsc"), ({"ifsc": "ABCD012345"}, "ifsc"), ({"ifsc": ""}, "ifsc"),
])
def test_half_filled_or_malformed_bank_details_are_refused(on, over, field):
    pg, biz, _ = on
    r = bank(pg, biz, **over)
    assert r.status_code == 422 and r.json()["error"]["field"] == field, r.text
    s = pg.client.get(f"/api/v1/b/{biz}/payments/settings", headers=as_user("alice")).json()
    assert s["bank_accounts"] == []


def test_bank_details_changed_by_someone_else_are_not_overwritten(on):
    pg, biz, _ = on
    assert unbank(pg, biz, 1).status_code == 409  # nothing saved
    assert bank(pg, biz).status_code == 200
    for r in (bank(pg, biz), bank(pg, biz, version=7), unbank(pg, biz, 7)):
        assert r.status_code == 409 and r.json()["error"]["code"] == "stale_record", r.text
    assert bank(pg, biz, position=2).status_code == 404  # one account for now


def test_only_the_owner_and_admin_of_the_business_change_its_bank_details(on):
    pg, biz, other = on
    assert bank(pg, biz, sub="cathy").status_code == 404 and bank(pg, biz, sub="bob").status_code == 404
    assert bank(pg, biz).status_code == 200
    assert unbank(pg, biz, 1, sub="cathy").status_code == 404 and unbank(pg, biz, 1, sub="bob").status_code == 404
    theirs = pg.client.get(f"/api/v1/b/{other}/payments/settings", headers=as_user("bob")).json()
    assert theirs["bank_accounts"] == []
    assert pg.client.get(f"/api/v1/b/{biz}/payments/settings", headers=as_user("bob")).status_code == 404
    with pg.app_rw.connect() as c, c.begin():
        ctx(c, user_id(pg.owner, "bob"), tenant=other)
        assert c.execute(text("select count(*) from sales.bank_accounts")).scalar() == 0
        assert c.execute(text("delete from sales.bank_accounts")).rowcount == 0
    with pg.app_rw.connect() as c, c.begin(), pytest.raises(Exception, match="row-level security"):
        ctx(c, user_id(pg.owner, "bob"), tenant=other)
        c.execute(text("insert into sales.bank_accounts (business_id, position, account_name, account_number, ifsc,"
                       " bank_name, updated_by) values (:b, 1, 'X', '12345', 'ABCD0123456', 'X', :u)"),
                  {"b": biz, "u": user_id(pg.owner, "bob")})


def test_support_sees_only_the_end_of_the_account_number(on):
    """Our support team, with access given, reads the settings the invoice pages use."""
    from types import SimpleNamespace

    from app.modules.sales import bank_accounts

    pg, biz, _ = on
    assert bank(pg, biz).status_code == 200
    with pg.owner.connect() as c:
        for grant, number in ((None, "001234567890"), (uuid.uuid4(), "••••7890")):
            uow = SimpleNamespace(tx=c, principal=SimpleNamespace(business_id=uuid.UUID(str(biz)), support_grant_id=grant))
            assert [a["account_number"] for a in bank_accounts.shown(uow)] == [number]
