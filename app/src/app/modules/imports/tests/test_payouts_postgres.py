"""Marketplace payout routes (#647) on PostgreSQL as app_rw: off by default, upload and read, refusals, overlapping
files counted once, held lines out of every total, roles, tenancy, insert-only lines, and nothing in GST filing
touched. Skipped unless PG_ADMIN_URL is set. Made-up sub-orders, transactions and amounts only."""

import uuid

import pytest
from sqlalchemy import text

from app.modules.imports import payouts_meesho as m

from .conftest import PG_ADMIN_URL, new_business, scalar
from . import test_payouts_amazon as amz
from . import test_payouts_flipkart as fk
from .test_payouts_meesho import line, workbook, zipped
from .test_uploads_postgres import get, post, run_jobs, shop  # noqa: F401  (shop is a fixture)

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")
ZIP = "application/zip"


def switch(pg, on: bool):
    """Flips the switch as test setup, with a refdata.loads row so the app reloads its refdata snapshot."""
    with pg.owner.begin() as c:
        c.execute(text("update refdata.values set value = :v where key = 'payouts.enabled'"),
                  {"v": "true" if on else "false"})
        c.execute(text("insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)"
                       " values (:i, 'test', '{}', 0, 0, 1)"), {"i": uuid.uuid4()})


@pytest.fixture()
def on(shop):  # noqa: F811
    switch(shop[0], True)
    try:
        yield shop
    finally:
        switch(shop[0], False)


def upload(shop_, content: bytes, name="meesho_PREVIOUS_PAYMENT.zip", sub="alice", marketplace="meesho"):
    pg, biz, _ = shop_
    started = post(pg, f"/api/v1/b/{biz}/payouts/files",
                   {"marketplace": marketplace, "file_name": name, "size_bytes": len(content)}, sub=sub,
                   key=uuid.uuid4().hex)
    assert started.status_code == 201, started.text
    up = started.json()["upload"]
    assert pg.client.post(up["url"], data=up["fields"], files={"file": (name, content, up["fields"].get("Content-Type", ZIP))}).status_code == 204
    file_id = started.json()["file_id"]
    assert post(pg, f"/api/v1/b/{biz}/payouts/files/{file_id}/complete", sub=sub).status_code == 202
    run_jobs(shop_)
    return get(pg, f"/api/v1/b/{biz}/payouts/files/{file_id}", sub).json()


AUGUST = [line(), line(sub="222222222222222222_1", txn="TXN-B", paid="2026-08-20", sale="", ret="-500.00",
                       status="Return", H="-80.00")]


def test_every_route_is_a_404_while_the_switch_is_off(shop):  # noqa: F811
    pg, biz, _ = shop
    assert scalar(pg.owner, "select value from refdata.values where key = 'payouts.enabled'") == "false"
    assert get(pg, f"/api/v1/b/{biz}/payouts").status_code == 404
    body = {"marketplace": "meesho", "file_name": "a.zip", "size_bytes": 10}
    assert post(pg, f"/api/v1/b/{biz}/payouts/files", body, key="k").status_code == 404
    assert post(pg, f"/api/v1/b/{biz}/payouts/files/{uuid.uuid4()}/complete").status_code == 404
    assert get(pg, f"/api/v1/b/{biz}/payouts/files/{uuid.uuid4()}").status_code == 404
    assert get(pg, f"/api/v1/b/{biz}/payouts/meesho/months/2026-08").status_code == 404


def test_a_file_is_read_and_the_month_adds_up(on):
    pg, biz, _ = on
    gst_before = scalar(pg.owner, "select count(*) from imports.documents")
    f = upload(on, zipped(workbook(AUGUST)))
    assert (f["status"], f["line_count"], f["held_count"]) == ("read", 2, 0)
    assert (f["period_from"], f["period_to"], f["other_counts"]) == ("2026-08-05", "2026-08-20", {})
    overview = get(pg, f"/api/v1/b/{biz}/payouts").json()
    assert overview["months"] == [{"month": "2026-08", "marketplace": "meesho", "lines": 2}]
    mo = get(pg, f"/api/v1/b/{biz}/payouts/meesho/months/2026-08").json()
    assert mo["totals"] == {"final_settlement": "-345.08", "sale_amount": "500.00", "return_amount": "-500.00",
                            "fees": "-340.00", "tcs": "-4.24", "tds": "-0.84", "compensation": "0.00",
                            "claims": "0.00", "recovery": "0.00"}
    assert (mo["transactions"], mo["replaced"], mo["held"]) == (2, 0, [])
    assert [ln["transaction_id"] for ln in mo["lines"]] == ["TXN-B", "TXN-A"]  # newest payment first
    assert mo["lines"][1]["parts"]["G"] == "-60.00" and "estimates" in mo["estimate_note"]
    assert get(pg, f"/api/v1/b/{biz}/payouts/meesho/months/2026-07").json()["lines"] == []
    # A payout is never a sale: nothing in GST filing changed (CLAUDE.md 11).
    assert scalar(pg.owner, "select count(*) from imports.documents") == gst_before
    data = pg.owner.connect().execute(text(
        "select data from platform.audit_log where action like 'imports.payout_file%'")).scalars().all()
    assert "TXN-A" not in str(data) and "111111111111111111_1" not in str(data)


def test_overlapping_files_count_each_line_once_and_the_later_file_wins(on):
    pg, biz, _ = on
    upload(on, zipped(workbook(AUGUST)))
    later = [line(final="360.00", G="-67.46"), line(sub="444444444444444444_1", txn="TXN-C", paid="2026-08-28")]
    second = upload(on, zipped(workbook(later)))
    assert second["status"] == "read"
    mo = get(pg, f"/api/v1/b/{biz}/payouts/meesho/months/2026-08").json()
    assert sorted(ln["transaction_id"] for ln in mo["lines"]) == ["TXN-A", "TXN-B", "TXN-C"]
    assert mo["replaced"] == 1
    a = next(ln for ln in mo["lines"] if ln["transaction_id"] == "TXN-A")
    assert (a["final_settlement"], a["file_id"]) == ("360.00", second["id"])
    assert scalar(pg.owner, "select count(*) from imports.payout_lines") == 4  # both files' lines are kept
    with pytest.raises(Exception, match="insert-only"):
        with pg.owner.begin() as c:
            c.execute(text("update imports.payout_lines set tcs = 0"))


def test_held_lines_are_kept_shown_and_in_no_total(on):
    pg, biz, _ = on
    f = upload(on, zipped(workbook([line(), line(sub="555555555555555555_1", txn="TXN-X", final="999.00")])))
    assert (f["line_count"], f["held_count"]) == (2, 1)
    mo = get(pg, f"/api/v1/b/{biz}/payouts/meesho/months/2026-08").json()
    assert mo["totals"]["final_settlement"] == "367.46" and len(mo["lines"]) == 1
    (held,) = mo["held"]
    assert (held["hold"], held["transaction_id"]) == ("parts_dont_add_up", "TXN-X")
    assert "isn't the sum of its parts" in held["hold_message"]


def test_refused_files(on):
    pg, biz, _ = on
    assert upload(on, b"not a zip")["reject_reason"] == "bad_zip"
    changed = upload(on, zipped(workbook([line()], columns=m.COLUMNS[:-1] + ("New",))))
    assert (changed["status"], changed["reject_reason"]) == ("rejected", "layout_changed")
    assert "layout we know" in changed["reject_message"]
    content = zipped(workbook(AUGUST))
    assert upload(on, content)["status"] == "read"
    assert upload(on, content)["reject_reason"] == "already_uploaded"
    for body, code in [({"marketplace": "meesho", "file_name": "p.pdf", "size_bytes": 10}, "file_type_not_allowed"),
                       ({"marketplace": "meesho", "file_name": "p.zip", "size_bytes": 10 ** 9}, "file_too_large")]:
        r = post(pg, f"/api/v1/b/{biz}/payouts/files", body, key=uuid.uuid4().hex)
        assert (r.status_code, r.json()["error"]["code"]) == (422, code)
    r = post(pg, f"/api/v1/b/{biz}/payouts/files", {"marketplace": "ajio", "file_name": "p.zip", "size_bytes": 10},
             key=uuid.uuid4().hex)
    assert r.status_code == 422
    for month in ("2026-13", "26-08", "x"):
        assert get(pg, f"/api/v1/b/{biz}/payouts/meesho/months/{month}").status_code == 404
    assert get(pg, f"/api/v1/b/{biz}/payouts/ajio/months/2026-08").status_code == 404


def test_roles(on):
    pg, biz, _ = on
    f = upload(on, zipped(workbook(AUGUST)), sub="adam")  # an admin uploads
    assert f["status"] == "read"
    assert get(pg, f"/api/v1/b/{biz}/payouts/meesho/months/2026-08", sub="cathy").status_code == 200  # the CA reads
    body = {"marketplace": "meesho", "file_name": "a.zip", "size_bytes": 10}
    assert post(pg, f"/api/v1/b/{biz}/payouts/files", body, sub="cathy", key="k").status_code == 404
    for path in ("payouts", "payouts/meesho/months/2026-08", f"payouts/files/{f['id']}"):
        assert get(pg, f"/api/v1/b/{biz}/{path}", sub="bill").status_code == 404  # billing sees nothing


def test_another_business_sees_nothing(on):
    pg, biz, _ = on
    f = upload(on, zipped(workbook(AUGUST)))
    other = new_business(pg, "bob")
    assert get(pg, f"/api/v1/b/{other}/payouts/files/{f['id']}", sub="bob").status_code == 404
    assert get(pg, f"/api/v1/b/{other}/payouts/meesho/months/2026-08", sub="bob").json()["lines"] == []
    assert get(pg, f"/api/v1/b/{other}/payouts", sub="bob").json() == {"months": [], "files": []}
    assert post(pg, f"/api/v1/b/{other}/payouts/files/{f['id']}/complete", sub="bob").status_code == 404
    assert get(pg, f"/api/v1/b/{biz}/payouts/meesho/months/2026-08", sub="bob").status_code == 404


def test_retries_give_the_same_file_and_job_and_a_redelivered_read_changes_nothing(on):
    pg, biz, queue = on
    content = zipped(workbook(AUGUST))
    body = {"marketplace": "meesho", "file_name": "p.zip", "size_bytes": len(content)}
    first = post(pg, f"/api/v1/b/{biz}/payouts/files", body, key="same-key")
    again = post(pg, f"/api/v1/b/{biz}/payouts/files", body, key="same-key")
    assert first.status_code == 201 and again.json()["file_id"] == first.json()["file_id"]
    file_id = first.json()["file_id"]
    up = first.json()["upload"]
    assert pg.client.post(up["url"], data=up["fields"], files={"file": ("p.zip", content, ZIP)}).status_code == 204
    one = post(pg, f"/api/v1/b/{biz}/payouts/files/{file_id}/complete").json()["job_id"]
    assert post(pg, f"/api/v1/b/{biz}/payouts/files/{file_id}/complete").json()["job_id"] == one
    run_jobs(on)
    assert get(pg, f"/api/v1/b/{biz}/payouts/files/{file_id}").json()["status"] == "read"
    queue.send({"type": "job.run", "job_id": one})  # the queue delivers the same job again
    assert run_jobs(on) == ["skipped"]
    assert scalar(pg.owner, "select count(*) from imports.payout_lines") == 2


def test_a_flipkart_file_is_read_beside_meesho_and_each_month_is_its_own(on):
    pg, biz, _ = on
    upload(on, zipped(workbook(AUGUST)))
    rows = [fk.line(), fk.line(item="300000000000000002", neft="NEFT-B", paid="2026-08-20", sale=0.0, refund=-500.0),
            fk.line(item="300000000000000003", neft="NEFT-B", paid="2026-08-20", final=1.0)]
    f = upload(on, fk.workbook(rows, ads_rows=[["NEFT-A", "2026-08-05", -100.0]]), name="settled.xlsx",
               marketplace="flipkart")
    assert (f["status"], f["marketplace"], f["report"]) == ("read", "flipkart", "settled_transactions")
    assert (f["line_count"], f["held_count"], f["other_counts"]) == (3, 1, {"Ads": 1})
    overview = get(pg, f"/api/v1/b/{biz}/payouts").json()
    assert overview["months"] == [{"month": "2026-08", "marketplace": "flipkart", "lines": 2},
                                  {"month": "2026-08", "marketplace": "meesho", "lines": 2}]
    mo = get(pg, f"/api/v1/b/{biz}/payouts/flipkart/months/2026-08").json()
    assert mo["totals"] == {"final_settlement": "-146.68", "sale_amount": "500.00", "return_amount": "-500.00",
                            "fees": "-141.60", "tcs": "-4.24", "tds": "-0.84", "compensation": "0.00",
                            "claims": "0.00", "recovery": "0.00"}
    assert (mo["transactions"], len(mo["lines"]), mo["held"][0]["hold"]) == (2, 2, "parts_dont_add_up")
    assert {ln["order_id"] for ln in mo["lines"]} == {"OD100000000000000001"}
    assert "Flipkart has settled" in mo["estimate_note"]
    # Meesho's month is untouched by the Flipkart file.
    assert get(pg, f"/api/v1/b/{biz}/payouts/meesho/months/2026-08").json()["totals"]["final_settlement"] == "-345.08"
    # A Flipkart file uploaded as Meesho is refused, and a marketplace not read yet is turned away.
    wrong = upload(on, fk.workbook([fk.line()]), name="settled.xlsx")
    assert wrong["reject_reason"] == "wrong_marketplace_flipkart"
    assert "choose Flipkart" in wrong["reject_message"]
    body = {"marketplace": "ajio", "file_name": "a.zip", "size_bytes": 10}
    assert post(pg, f"/api/v1/b/{biz}/payouts/files", body, key=uuid.uuid4().hex).status_code == 422


def test_an_amazon_report_is_read_and_transfers_are_not_earnings(on):
    pg, biz, _ = on
    rows = [amz.row(**amz.SALE),
            amz.row(kind="Shipping Services", sku="", description="Easy Ship weight handling fees",
                    **{"other transaction fees": "-64.90"}),
            amz.row(kind="Transfer", order="", sku="", description="To account ending with: 000",
                    posted="29 Oct 2026 11:47:11 pm UTC", other="-100.00"),
            amz.row(sku="SKU-9", total="1.00", **amz.SALE)]
    f = upload(on, amz.report(rows), name="2026OctMonthlyUnifiedTransaction.csv", marketplace="amazon")
    assert (f["status"], f["report"], f["line_count"], f["held_count"]) == ("read", "transactions", 4, 1)
    mo = get(pg, f"/api/v1/b/{biz}/payouts/amazon/months/2026-10").json()
    assert mo["totals"] == {"final_settlement": "130.90", "sale_amount": "199.00", "return_amount": "0.00",
                            "fees": "-67.26", "tcs": "-0.84", "tds": "0.00", "compensation": "0.00",
                            "claims": "0.00", "recovery": "0.00"}
    transfer = next(ln for ln in mo["lines"] if ln["price_type"] == "Transfer")
    assert (transfer["final_settlement"], transfer["parts"]) == ("0.00", {"transfer_to_bank": "-100.00"})
    assert transfer["payment_date"] == "2026-10-30" and "transfers to your bank" in mo["estimate_note"]
    assert {ln["order_id"] for ln in mo["lines"] if ln["price_type"] == "Order"} == {"111-1111111-1111111"}
    assert mo["held"][0]["hold"] == "parts_dont_add_up"
    stored = pg.owner.connect().execute(text("select row_to_json(l)::text from imports.payout_lines l")).scalars().all()
    assert "MADE-UP" not in str(stored) and "Made-up product" not in str(stored)
    # The same report uploaded as Flipkart names Amazon.
    wrong = upload(on, amz.report(rows[:1]), name="t.csv", marketplace="flipkart")
    assert wrong["reject_reason"] == "wrong_marketplace_amazon"
