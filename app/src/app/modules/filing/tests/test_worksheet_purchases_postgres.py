"""Purchase tax on the GSTR-3B worksheet (#546, D-129): the confirmed purchase bills of the return's period, totalled for
4(A)(5), with the bills kept out and why. On PostgreSQL as app_rw through the route; purchases are seeded as the database
holds them. Plus the rules on their own, without a database."""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.modules.filing import entitlement
from app.modules.filing.gstr3b import purchases as pt

from .conftest import PG_ADMIN_URL, as_user, new_business, seed_member
from .test_period_files_postgres import seed
from .test_worksheet_postgres import ws  # noqa: F401  (a fixture)

D = Decimal
HERE = "19ABCDE1234F1Z5"  # a supplier in the business's own state (19)
AWAY = "29ABCDE1234F1Z5"  # a supplier in another state


def bill(pg, number, on, *, supplier=HERE, purpose="resale", rc=False, cgst="18.00", sgst="18.00", igst="0", lines=1, biz,
         received=None):
    f, d, r = (uuid.uuid4() for _ in range(3))
    seed(pg, "insert into imports.purchase_files (id, business_id, s3_key, file_name, size_bytes, kind, status, created_by,"
             " purpose) values (:f, :b, 'k', 'bill.pdf', 5, 'pdf', 'read', :u, :pu)", f=f, b=biz, u=uuid.uuid4(),
         pu=purpose)
    seed(pg, "insert into imports.purchase_drafts (id, business_id, file_id, ordinal, reader_id, pages)"
             " values (:d, :b, :f, 1, 'pdf_text_v1', '{1}')", d=d, b=biz, f=f)
    seed(pg, "insert into imports.purchase_reviews (id, business_id, draft_id, decision, supplier_gstin, doc_number, doc_key,"
             " fy, doc_date, created_by, purpose, reverse_charge, received_on) values (:r, :b, :d, 'confirmed', :g, :n, :n,"
             " '2026-27', :on, :u, :pu, :rc, :ro)", r=r, b=biz, d=d, g=supplier, n=number, on=on, u=uuid.uuid4(), pu=purpose,
         rc=rc, ro=received)
    stock = purpose == "resale"
    pg.last_review = r
    for no in range(1, lines + 1):
        seed(pg, "insert into imports.purchase_review_lines (id, business_id, review_id, line_no, product_id,"
                 " created_product, product_name, hsn, quantity, taxable_value, gst_rate, igst, cgst, sgst, purpose)"
                 " values (:l, :b, :r, :no, :p, :cp, 'Item', :h, :q, 200, 18, :ig, :cg, :sg, :pu)",
             l=uuid.uuid4(), b=biz, r=r, no=no, p=uuid.uuid4() if stock else None, cp=stock, h="6109" if stock else None,
             q=1 if stock else None, ig=D(igst), cg=D(cgst), sg=D(sgst), pu=purpose)


def supplier_note(pg, review, number, on, *, kind="credit", supplier=HERE, cgst="9.00", sgst="9.00", igst="0", biz):
    seed(pg, "insert into imports.purchase_notes (id, business_id, review_id, kind, supplier_gstin, note_number, note_key,"
             " fy, note_date, taxable_value, igst, cgst, sgst, created_by) values (:i, :b, :r, :k, :g, :n, :n, '2026-27',"
             " :on, 50, :ig, :cg, :sg, :u)", i=uuid.uuid4(), b=biz, r=review, k=kind, g=supplier, n=number, on=on,
         ig=D(igst), cg=D(cgst), sg=D(sgst), u=uuid.uuid4())


def route(b, inst):
    return f"/api/v1/b/{b}/returns/{inst}/worksheet/purchases"


@pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")
def test_the_periods_bills_are_totalled_for_4a5_with_the_kept_out_ones_named(ws):  # noqa: F811
    pg, b, g3, _, _ = ws
    bill(pg, "G-1", date(2026, 10, 3), lines=2, biz=b)  # 36 + 36
    bill(pg, "S-1", date(2026, 10, 9), purpose="business_use", cgst="45.00", sgst="45.00", biz=b)
    bill(pg, "S-2", date(2026, 10, 31), purpose="business_use", supplier=AWAY, igst="36.00", cgst="0", sgst="0", biz=b)
    bill(pg, "RC-1", date(2026, 10, 10), purpose="business_use", rc=True, biz=b)
    bill(pg, "AWAY-1", date(2026, 10, 11), supplier=AWAY, biz=b)
    bill(pg, "COMP-1", date(2026, 10, 12), cgst="0", sgst="0", biz=b)
    bill(pg, "NOV-1", date(2026, 11, 1), biz=b)  # next period
    bill(pg, "SEP-1", date(2026, 9, 30), biz=b)  # last period
    other = new_business(pg, "bob")
    bill(pg, "THEIRS-1", date(2026, 10, 3), biz=other)
    r = pg.client.get(route(b, g3), headers=as_user("alice"))
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["period_start"], out["period_end"]) == ("2026-10-01", "2026-10-31")
    assert [(s["key"], s["bills"], s["taxes"]) for s in out["sections"]] == [
        ("resale", 1, {"igst": "0", "cgst": "36.00", "sgst": "36.00", "cess": "0"}),
        ("business_use", 2, {"igst": "36.00", "cgst": "45.00", "sgst": "45.00", "cess": "0"}),
    ]
    assert out["total"] == {"igst": "36.00", "cgst": "81.00", "sgst": "81.00", "cess": "0"}
    assert out["copy_to"] == {"igst": "t4a.other.igst", "cgst": "t4a.other.cgst", "sgst": "t4a.other.sgst",
                              "cess": "t4a.other.cess"}
    assert [(e["key"], e["bills"], e["refs"]) for e in out["excluded"]] == [
        ("reverse_charge", 1, ["RC-1"]), ("other_state_cgst_sgst", 1, ["AWAY-1"]), ("no_tax", 1, ["COMP-1"])]
    assert all(e["text"] for e in out["excluded"])
    assert "GSTR-2B" in out["warning"] and "17(5)" in out["blocked_note"] and "16(3)" in out["depreciation_note"]


@pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")
def test_marketplace_fee_bills_count_for_4a5_exactly_as_business_use_bills_do(ws):  # noqa: F811
    """D-226: the same bills under Marketplace fees give the same 4(A)(5) figures, kept-out lists and note totals as under
    Setup and business use; only the section row they are listed in differs."""
    pg, b, g3, _, _ = ws

    def figures():
        out = pg.client.get(route(b, g3), headers=as_user("alice")).json()
        return out, (out["total"], out["excluded"], out["notes"])

    bill(pg, "G-1", date(2026, 10, 3), biz=b)  # 18 + 18, goods
    empty, _ = figures()
    assert [s["key"] for s in empty["sections"]] == ["resale", "business_use"]  # no fee bills: no fee row
    ids = []
    for purpose in ("business_use", "marketplace_fees"):
        bill(pg, f"FEE-{purpose}", date(2026, 10, 9), purpose=purpose, supplier=AWAY, igst="9.18", cgst="0", sgst="0",
             biz=b)
        ids.append(pg.last_review)
        bill(pg, f"RC-{purpose}", date(2026, 10, 10), purpose=purpose, rc=True, biz=b)
        supplier_note(pg, ids[-1], f"CN-{purpose}", date(2026, 10, 12), supplier=AWAY, igst="1.00", cgst="0", sgst="0",
                      biz=b)
        if purpose == "business_use":
            _, as_setup = figures()
            seed(pg, "update imports.purchase_reviews set purpose = 'marketplace_fees' where id = :r", r=ids[0])
            seed(pg, "update imports.purchase_review_lines set purpose = 'marketplace_fees' where review_id = :r", r=ids[0])
            out, as_fees = figures()
            assert as_fees == as_setup  # the very same bills, read under the other section: not a paisa changes
            assert [(s["key"], s["bills"], s["taxes"]["igst"]) for s in out["sections"]] == [
                ("resale", 1, "0"), ("business_use", 0, "0"), ("marketplace_fees", 1, "9.18")]
    out, _ = figures()
    assert out["total"] == {"igst": "16.36", "cgst": "18.00", "sgst": "18.00", "cess": "0"}  # 9.18 x 2 - 1 x 2
    assert [(e["key"], e["bills"]) for e in out["excluded"]] == [("reverse_charge", 2)]


@pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")
def test_a_bill_counts_in_the_month_its_goods_arrived(ws):  # noqa: F811
    pg, b, g3, _, _ = ws
    bill(pg, "LATE-1", date(2026, 9, 28), received=date(2026, 10, 5), biz=b)  # billed last period, arrived in this one
    bill(pg, "EARLY-1", date(2026, 10, 28), received=date(2026, 11, 2), biz=b)  # billed in this period, arrives in the next
    bill(pg, "PLAIN-1", date(2026, 10, 15), biz=b)
    out = pg.client.get(route(b, g3), headers=as_user("alice")).json()
    assert out["sections"][0]["bills"] == 2
    assert out["total"]["cgst"] == "36.00"


@pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")
def test_supplier_notes_count_in_their_own_month_credit_off_and_debit_on(ws):  # noqa: F811
    pg, b, g3, _, _ = ws
    bill(pg, "SEP-1", date(2026, 9, 10), biz=b)  # last period's bill
    sep = pg.last_review
    bill(pg, "OCT-1", date(2026, 10, 3), biz=b)  # 18 + 18
    oct_ = pg.last_review
    supplier_note(pg, sep, "CN-1", date(2026, 10, 5), biz=b)  # credit on last month's bill, dated this month
    supplier_note(pg, oct_, "DN-1", date(2026, 10, 6), kind="debit", cgst="1.00", sgst="1.00", biz=b)
    supplier_note(pg, oct_, "CN-NOV", date(2026, 11, 2), biz=b)  # next month's
    bill(pg, "RC-1", date(2026, 9, 1), rc=True, biz=b)
    supplier_note(pg, pg.last_review, "CN-RC", date(2026, 10, 7), biz=b)  # follows its reverse-charge bill out
    bill(pg, "Z-1", date(2026, 9, 1), biz=b)
    supplier_note(pg, pg.last_review, "CN-Z", date(2026, 10, 8), cgst="0", sgst="0", biz=b)  # no tax: changes nothing
    out = pg.client.get(route(b, g3), headers=as_user("alice")).json()
    assert [(n["key"], n["notes"], n["taxes"]["cgst"], n["refs"]) for n in out["notes"]] == [
        ("credit", 1, "9.00", ["CN-1 (on SEP-1)"]), ("debit", 1, "1.00", ["DN-1 (on OCT-1)"])]
    assert out["total"]["cgst"] == "10.00"  # 18 - 9 + 1
    assert [(e["key"], e["bills"], e["notes"], e["refs"]) for e in out["excluded"]] == [
        ("reverse_charge", 0, 1, ["CN-RC (on RC-1)"])]


@pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")
def test_the_route_is_scoped_to_the_business_the_form_and_the_plan(ws):  # noqa: F811
    pg, b, g3, g1, _ = ws
    assert pg.client.get(route(b, g1), headers=as_user("alice")).status_code == 404  # a GSTR-1 is not a 3B
    assert pg.client.get(route(b, uuid.uuid4()), headers=as_user("alice")).status_code == 404
    other = new_business(pg, "bob")
    assert pg.client.get(route(other, g3), headers=as_user("bob")).status_code == 404
    seed_member(pg, b, "carol", "billing")
    assert pg.client.get(route(b, g3), headers=as_user("carol")).status_code == 404
    entitlement.set_check(lambda tx, business: False)
    assert pg.client.get(route(b, g3), headers=as_user("alice")).status_code == 409


def test_a_bill_is_kept_out_for_the_first_reason_that_applies():
    def b(**kw):
        return {"reverse_charge": False, "supplier_gstin": HERE, "doc_number": "X", "purpose": "resale",
                "igst": D(0), "cgst": D(9), "sgst": D(9), "cess": D(0), **kw}

    assert pt.reason_for(b(), "19") is None
    assert pt.reason_for(b(reverse_charge=True, supplier_gstin=AWAY), "19") == "reverse_charge"
    assert pt.reason_for(b(supplier_gstin=AWAY), "19") == "other_state_cgst_sgst"
    assert pt.reason_for(b(supplier_gstin=AWAY, igst=D(18), cgst=D(0), sgst=D(0)), "19") is None
    assert pt.reason_for(b(cgst=D(0), sgst=D(0)), "19") == "no_tax"
    assert pt.reason_for(b(cgst=D(0), sgst=D(0), cess=D(5)), "19") is None
    got = pt.totals([b(), b(purpose="business_use", cgst=D("0.10"), sgst=D("0.10")), b(reverse_charge=True)], "19")
    assert got.total == {"igst": D(0), "cgst": D("9.10"), "sgst": D("9.10"), "cess": D(0)}
    assert [g.key for g in got.excluded] == ["reverse_charge"] and got.excluded[0].refs == ["X"]
    many = pt.totals([b(reverse_charge=True, doc_number=str(n)) for n in range(25)], "19")
    assert (many.excluded[0].bills, len(many.excluded[0].refs)) == (25, pt.MAX_REFS)


def g2b(pg, period, rows, *, biz):
    """A read GSTR-2B file for `period` with `rows` of (number, supplier, doc_type, igst, cgst, itc_available)."""
    f = uuid.uuid4()
    seed(pg, "insert into imports.gstr2b_files (id, business_id, s3_key, file_name, size_bytes, status, checksum_sha256,"
             " period, record_count, created_by) values (:f, :b, 'k', '2b.json', 5, 'read', :c, :p, :n, :u)",
         f=f, b=biz, c=uuid.uuid4().hex * 2, p=period, n=len(rows), u=uuid.uuid4())
    for pos, (number, supplier, kind, igst, cgst, itc) in enumerate(rows, 1):
        seed(pg, "insert into imports.gstr2b_records (id, business_id, file_id, position, section, doc_type, supplier_gstin,"
                 " doc_number, doc_key, doc_date, fy, reverse_charge, itc_available, taxable_value, igst, cgst, sgst)"
                 " values (:i, :b, :f, :pos, :s, :k, :g, :n, :n, '2026-10-10', '2026-27', false, :itc, 100, :ig, :cg, :cg)",
             i=uuid.uuid4(), b=biz, f=f, pos=pos, s="cdnr" if kind == "credit" else "b2b", k=kind, g=supplier, n=number,
             itc=itc, ig=D(igst), cg=D(cgst))


@pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")
def test_with_the_periods_2b_uploaded_4a5_follows_the_2b_and_the_bills_are_the_check(ws):  # noqa: F811
    pg, b, g3, _, _ = ws
    bill(pg, "IN-1", date(2026, 10, 3), cgst="18.00", sgst="18.00", biz=b)  # in the 2B
    bill(pg, "NOT-1", date(2026, 10, 4), supplier=AWAY, igst="65.44", cgst="0", sgst="0", biz=b)  # not in the 2B
    g2b(pg, "2026-10", [("IN-1", HERE, "invoice", "0", "18.00", True),
                        ("FEE-1", AWAY, "invoice", "22.48", "0", True),  # no bill in Kartaa: still counted
                        ("CN-9", AWAY, "credit", "9.54", "0", True),  # supplier credit note: taken off
                        ("BLK-1", AWAY, "invoice", "50.00", "0", False)], biz=b)  # ITC not available
    other = new_business(pg, "bob")
    g2b(pg, "2026-10", [("THEIRS", HERE, "invoice", "0", "99.00", True)], biz=other)
    out = pg.client.get(route(b, g3), headers=as_user("alice")).json()
    assert out["source"] == "gstr2b"
    assert out["total"] == {"igst": "12.94", "cgst": "18.00", "sgst": "18.00", "cess": "0"}
    got = out["gstr2b"]
    assert got["periods"] == ["2026-10"] and got["missing"] == []
    assert [(g["key"], g["count"]) for g in got["counted"]] == [("matched", 1), ("no_bill", 1), ("credit", 1)]
    assert [(g["key"], g["refs"]) for g in got["listed"]] == [
        ("not_in_2b", [f"NOT-1 ({AWAY})"]), ("not_available", [f"BLK-1 ({AWAY})"])]
    assert all(g["text"] for g in got["counted"] + got["listed"])
    assert out["sections"][0]["bills"] == 2  # the bills' own totals are still shown, as the check


@pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")
def test_without_a_2b_the_total_stays_the_bills_total(ws):  # noqa: F811
    pg, b, g3, _, _ = ws
    bill(pg, "IN-1", date(2026, 10, 3), biz=b)
    out = pg.client.get(route(b, g3), headers=as_user("alice")).json()
    assert out["source"] == "bills" and out["gstr2b"] is None and out["total"]["cgst"] == "18.00"


def own_note(pg, number, on, *, kind="credit", supplier=AWAY, igst="9.18", biz, rc=False):
    """A supplier note with no bill in Kartaa (#890), like Amazon's fee credit notes."""
    seed(pg, "insert into imports.purchase_notes (id, business_id, review_id, kind, supplier_gstin, note_number, note_key,"
             " fy, note_date, taxable_value, igst, created_by, purpose, reverse_charge) values (:i, :b, null, :k, :g, :n,"
             " :n, '2026-27', :on, 51, :ig, :u, 'business_use', :rc)", i=uuid.uuid4(), b=biz, k=kind, g=supplier,
         n=number, on=on, ig=D(igst), u=uuid.uuid4(), rc=rc)


@pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")
def test_a_note_without_a_bill_nets_the_bills_total_like_a_note_on_a_bill(ws):  # noqa: F811
    pg, b, g3, _, _ = ws
    bill(pg, "FEE-1", date(2026, 10, 3), supplier=AWAY, igst="22.48", cgst="0", sgst="0", biz=b)
    own_note(pg, "KA-C-1", date(2026, 10, 9), biz=b)
    own_note(pg, "KA-C-RC", date(2026, 10, 9), biz=b, rc=True)  # its own reverse-charge tick keeps it out
    out = pg.client.get(route(b, g3), headers=as_user("alice")).json()
    assert out["source"] == "bills" and out["total"]["igst"] == "13.30"  # 22.48 - 9.18
    assert [(n["key"], n["refs"]) for n in out["notes"]] == [("credit", [f"KA-C-1 (on {AWAY})"])]
    assert [(e["key"], e["notes"]) for e in out["excluded"]] == [("reverse_charge", 1)]


@pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")
def test_with_the_2b_uploaded_a_recorded_note_is_not_taken_off_twice(ws):  # noqa: F811
    pg, b, g3, _, _ = ws
    g2b(pg, "2026-10", [("FEE-1", AWAY, "invoice", "22.48", "0", True), ("KA-C-1", AWAY, "credit", "9.18", "0", True)],
        biz=b)
    before = pg.client.get(route(b, g3), headers=as_user("alice")).json()
    own_note(pg, "KA-C-1", date(2026, 10, 10), biz=b)
    after = pg.client.get(route(b, g3), headers=as_user("alice")).json()
    assert before["source"] == after["source"] == "gstr2b"
    assert before["total"]["igst"] == after["total"]["igst"] == "13.30"  # the 2B's credit note, once
