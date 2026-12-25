"""The round-off setting (#780, D-174): off by default; when on, an issued invoice's total is a whole rupee with the
difference on its own line, and payments, the UPI QR, notes and the GSTR-1 lines all use that printed total.

Made-up data. Skipped unless PG_ADMIN_URL points at a disposable server.
"""

import uuid
from decimal import Decimal

import pytest
import segno
from sqlalchemy import text

from .conftest import PG_ADMIN_URL, as_user
from .test_credit_notes_postgres import invoice, note, returned, state
from .test_debit_notes_postgres import by_value, debit, rendered
from .test_drafts_api_postgres import create, make_customer, make_product
from .test_finalize_live_postgres import flip_live, live  # noqa: F401
from .test_finalize_postgres import fin, shop, switch  # noqa: F401
from .test_payments_postgres import money, pay, payments_switch

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")
D = Decimal


def round_off(pg, biz, on: bool):
    got = pg.client.get(f"/api/v1/b/{biz}/profile", headers=as_user("alice")).json()
    r = pg.client.patch(f"/api/v1/b/{biz}/profile", json={"round_off_total": on},
                        headers={**as_user("alice"), "If-Match": str(got["version"])})
    assert r.status_code == 200, r.text


def exact(doc) -> Decimal:
    return sum(D(doc[k]) for k in ("taxable_total", "cgst_total", "sgst_total", "igst_total"))


def credit_value(line, taxable):
    return {"reason": "value_too_high", "lines": [{"original_line_id": line, "taxable": taxable}]}


def line_of(pg, biz, inv):
    return state(pg, biz, inv["id"]).json()["lines"][0]["original_line_id"]


@pytest.mark.parametrize("price, total, off", [
    ("85.16", "100.00", "-0.49"),  # 85.16 + 15.33 = 100.49
    ("85.17", "101.00", "0.50"),  # 85.17 + 15.33 = 100.50
])
def test_on_rounds_the_total_and_off_keeps_the_paise(shop, price, total, off):  # noqa: F811
    pg, biz, _ = shop
    switch(pg, True)
    before = invoice(pg, biz, qty="1", price=price)
    assert (before["round_off"], D(before["doc_total"])) == ("0.00", exact(before))
    round_off(pg, biz, True)
    inv = invoice(pg, biz, qty="1", price=price)
    assert (inv["doc_total"], inv["round_off"]) == (total, off)
    assert exact(inv) == exact(before)  # taxable value and tax are the same as without it
    with pg.owner.connect() as c:
        marks = c.execute(text("select print ? 'round_off' from sales.documents order by finalized_at")).scalars().all()
        words = c.execute(text("select amount_in_words from sales.documents where id = :d"), {"d": inv["id"]}).scalar()
        same = c.execute(text("select doc_total from sales.documents where id = :d"), {"d": before["id"]}).scalar()
    assert marks == [False, True] and "paise" not in words.lower()
    assert same == D(before["doc_total"])  # an issued invoice never changes
    round_off(pg, biz, False)
    assert invoice(pg, biz, qty="1", price=price)["doc_total"] == before["doc_total"]


def test_the_draft_shows_the_total_that_is_issued(shop):  # noqa: F811
    pg, biz, _ = shop
    switch(pg, True)
    round_off(pg, biz, True)
    body = {"customer_id": make_customer(pg, biz), "lines": [
        {"product_id": make_product(pg, biz, hsn="340111"), "quantity": "1", "unit_price": "85.16"}]}
    d = create(pg, biz, body).json()
    assert (d["computation"]["round_off"], d["computation"]["doc_total"]) == ("-0.49", "100.00")
    assert fin(pg, biz, d).json()["doc_total"] == "100.00"


def test_payments_and_the_balance_use_the_printed_total(shop):  # noqa: F811
    pg, biz, _ = shop
    switch(pg, True)
    payments_switch(pg, True)
    round_off(pg, biz, True)
    inv = invoice(pg, biz, qty="1", price="85.16")
    assert money(pg, biz, inv["id"]).json()["balance"] == "100.00"
    assert pay(pg, biz, inv["id"], "100.00").status_code == 201
    assert money(pg, biz, inv["id"]).json()["balance"] == "0.00"


@pytest.mark.parametrize("later", [True, False])
def test_notes_follow_their_invoice_and_a_full_credit_ends_at_zero(shop, later):  # noqa: F811
    """Three returns of one unit each, whatever the setting is by then: whole rupees, and the last takes what is left."""
    pg, biz, _ = shop
    switch(pg, True)
    round_off(pg, biz, True)
    inv = invoice(pg, biz, qty="3", price="85.16")  # 255.48 + 45.99 = 301.47 -> 301
    assert inv["doc_total"] == "301.00"
    round_off(pg, biz, later)
    line = line_of(pg, biz, inv)
    notes = [note(pg, biz, inv["id"], returned(line, "1")).json() for _ in range(3)]
    assert [n["doc_total"] for n in notes] == ["100.00", "100.00", "101.00"]
    assert all(D(n["round_off"]) == D(n["doc_total"]) - exact(n) for n in notes)
    assert sum(exact(n) for n in notes) == exact(inv)  # the tax given back is exactly the tax charged
    assert state(pg, biz, inv["id"]).json()["remaining_total"] == "0.00"


def test_a_debit_note_rounds_too_and_a_credit_of_everything_clears_both(shop):  # noqa: F811
    pg, biz, _ = shop
    switch(pg, True)
    round_off(pg, biz, True)
    inv = invoice(pg, biz, qty="1", price="85.16")
    line = line_of(pg, biz, inv)
    dn = debit(pg, biz, inv["id"], by_value(line, "10.00")).json()  # 11.80 -> 12
    assert (dn["doc_total"], dn["round_off"]) == ("12.00", "0.20")
    cn = note(pg, biz, inv["id"], credit_value(line, "95.16")).json()
    assert cn["doc_total"] == "112.00"
    assert state(pg, biz, inv["id"]).json()["remaining_total"] == "0.00"


def test_a_note_on_an_exact_invoice_stays_exact_after_the_setting_is_turned_on(shop):  # noqa: F811
    pg, biz, _ = shop
    switch(pg, True)
    inv = invoice(pg, biz, qty="1", price="85.16")
    round_off(pg, biz, True)
    cn = note(pg, biz, inv["id"], credit_value(line_of(pg, biz, inv), "10.00")).json()
    assert (cn["doc_total"], cn["round_off"]) == ("11.80", "0.00")


def test_an_invoice_that_needed_no_rounding_still_rounds_its_notes(shop):  # noqa: F811
    pg, biz, _ = shop
    switch(pg, True)
    round_off(pg, biz, True)
    inv = invoice(pg, biz, qty="1", price="100.00")
    assert (inv["doc_total"], inv["round_off"]) == ("118.00", "0.00")
    cn = note(pg, biz, inv["id"], credit_value(line_of(pg, biz, inv), "10.00")).json()
    assert (cn["doc_total"], cn["round_off"]) == ("12.00", "0.20")


def test_the_return_carries_the_printed_total_with_exact_value_and_tax(live):  # noqa: F811
    """GSTR-1's invoice value is what the invoice says; its taxable value and tax are the exact ones."""
    pg, biz = live
    flip_live(pg, True)
    round_off(pg, biz, True)
    inv = invoice(pg, biz, qty="1", price="85.16")
    cn = note(pg, biz, inv["id"], credit_value(line_of(pg, biz, inv), "10.00")).json()
    assert (inv["doc_total"], cn["doc_total"]) == ("100.00", "12.00")
    with pg.owner.connect() as c:
        rows = {str(r.source_id): r for r in c.execute(text(
            "select source_id, doc_value, taxable_value, igst + cgst + sgst as tax from filing.v_supply_lines"))}
    assert (rows[inv["id"]].doc_value, rows[inv["id"]].taxable_value, rows[inv["id"]].tax) == (
        D("100.00"), D("85.16"), D("15.33"))
    assert rows[cn["id"]].doc_value == D("12.00") and rows[cn["id"]].taxable_value + rows[cn["id"]].tax == exact(cn)


def test_the_pdf_of_an_invoice_and_its_notes_prints_the_signed_round_off(shop):  # noqa: F811
    from app.modules.sales import document_pdf

    pg, biz, _ = shop
    switch(pg, True)
    round_off(pg, biz, True)
    down, up, even = (invoice(pg, biz, qty="1", price=p) for p in ("85.16", "85.17", "100.00"))
    line = line_of(pg, biz, down)
    cn = note(pg, biz, down["id"], credit_value(line, "10.00")).json()
    dn = debit(pg, biz, down["id"], by_value(line, "10.50")).json()  # 12.39 -> 12
    with pg.owner.connect() as c:
        pages = {d["id"]: rendered(document_pdf.build(c, biz, uuid.UUID(d["id"])))[0] for d in (down, up, even, cn, dn)}
    for doc, amount in ((down, "-0.49"), (up, "+0.50"), (cn, "+0.20"), (dn, "-0.39")):
        assert f'<tr><td>Round off</td><td class="n">{amount}</td></tr>' in pages[doc["id"]]
    assert "Round off" not in pages[even["id"]]  # 118.00 needed no rounding


@pytest.mark.parametrize("price, total", [("85.16", "100.00"), ("85.17", "101.00")])
def test_the_upi_qr_asks_for_the_rounded_total(shop, price, total):  # noqa: F811
    """The QR on the PDF carries the printed total, so the buyer pays what the invoice says (Pankaj, 2026-12-25)."""
    from app.modules.sales import document_pdf

    pg, biz, _ = shop
    switch(pg, True)
    payments_switch(pg, True)
    round_off(pg, biz, True)
    r = pg.client.put(f"/api/v1/b/{biz}/payments/settings", headers=as_user("alice"),
                      json={"upi_id": "shop@okhdfc", "upi_name": "Test Shop", "version": 0})
    assert r.status_code == 200, r.text
    inv = invoice(pg, biz, qty="1", price=price)
    with pg.owner.connect() as c:
        body = document_pdf.build(c, biz, uuid.UUID(inv["id"]))
    link = document_pdf.upi_link("shop@okhdfc", "Test Shop", total, inv["doc_number"])
    matrix = ["".join("1" if m else "0" for m in row) for row in segno.make(link, error="m", micro=False).matrix]
    assert (body["totals"]["total"], body["upi"]["amount"]) == (total, total)
    assert body["upi"]["qr"] == matrix
