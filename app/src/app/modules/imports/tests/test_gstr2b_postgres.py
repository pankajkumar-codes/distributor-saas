"""GSTR-2B matching routes (#597) on PostgreSQL as app_rw: off by default, upload and read, refusals, a re-upload that
replaces a period, matching against confirmed bills and supplier notes, roles, tenancy and insert-only records. Skipped
unless PG_ADMIN_URL is set. Made-up GSTINs and figures only."""

import json
import uuid

import pytest
from sqlalchemy import text

from app import api as app_api
from platform_common.clock import get_clock

from .conftest import PG_ADMIN_URL, new_business, scalar
from .test_purchase_notes_postgres import a_bill, note
from .test_purchases_postgres import SUPPLIER, shop  # noqa: F401  (shop is a fixture)
from .test_uploads_postgres import get, post, run_jobs
from .test_uploads_postgres import shop as plain_shop  # noqa: F401  (a fixture shop needs)
from .test_gstr2b import OWN, S1, sample

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")


def switch(pg, on: bool):
    """Flips the switch as test setup, with a refdata.loads row so the app reloads its refdata snapshot."""
    with pg.owner.begin() as c:
        c.execute(text("update refdata.values set value = :v where key = 'purchases.gstr2b.enabled'"),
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


def doc(gstin=OWN, **changes) -> bytes:
    """The sample, with the confirmed bill's supplier in place of the made-up one."""
    d = json.loads(json.dumps(sample()).replace(S1, SUPPLIER))
    d["data"]["gstin"] = gstin
    d["data"].update(changes)
    return json.dumps(d).encode()


def upload(shop_, content: bytes, name="gstr2b.json", sub="alice"):
    pg, biz, _ = shop_
    started = post(pg, f"/api/v1/b/{biz}/gstr2b/files", {"file_name": name, "size_bytes": len(content)}, sub=sub,
                   key=uuid.uuid4().hex)
    assert started.status_code == 201, started.text
    up = started.json()["upload"]
    assert pg.client.post(up["url"], data=up["fields"], files={"file": (name, content, "application/json")}).status_code == 204
    file_id = started.json()["file_id"]
    assert post(pg, f"/api/v1/b/{biz}/gstr2b/files/{file_id}/complete", sub=sub).status_code == 202
    run_jobs(shop_)
    return get(pg, f"/api/v1/b/{biz}/gstr2b/files/{file_id}", sub).json()


def test_every_route_is_a_404_while_the_switch_is_off(shop):  # noqa: F811
    pg, biz, _ = shop
    # The row in force on the shop's frozen day (13 Nov 2026), not whichever of the key's rows Postgres returns first:
    # the switch-on row from 15 Dec 2026 (D-164) is a second row (#884).
    day = app_api.app.dependency_overrides[get_clock]().now().date()
    assert scalar(pg.owner, "select value from refdata.values where key = 'purchases.gstr2b.enabled' and valid_from <= :d"
                            " order by valid_from desc limit 1", d=day) == "false"
    assert get(pg, f"/api/v1/b/{biz}/gstr2b").status_code == 404
    assert post(pg, f"/api/v1/b/{biz}/gstr2b/files", {"file_name": "a.json", "size_bytes": 10}).status_code == 404
    assert get(pg, f"/api/v1/b/{biz}/gstr2b/periods/2026-07").status_code == 404
    assert get(pg, f"/api/v1/b/{biz}/gstr2b/files/{uuid.uuid4()}").status_code == 404


def test_a_gstr2b_is_read_and_matched_with_bills_and_supplier_notes(on):
    pg, biz, _ = on
    review = a_bill(on)  # SUP-1, 2026-07-03, taxable 300, CGST 27, SGST 27
    made = post(pg, f"/api/v1/b/{biz}/purchase-invoices/{review}/notes", note(), key=uuid.uuid4().hex)  # CN-1
    assert made.status_code == 201, made.text
    f = upload(on, doc())
    assert (f["status"], f["period"], f["record_count"], f["generated_on"]) == ("read", "2026-07", 7, "2026-08-14")
    assert f["other_counts"] == {"impg": 1, "isd": 1}
    overview = get(pg, f"/api/v1/b/{biz}/gstr2b").json()
    assert [(p["period"], p["replaced"]) for p in overview["periods"]] == [("2026-07", 0)]
    rep = get(pg, f"/api/v1/b/{biz}/gstr2b/periods/2026-07").json()
    by = {r["record"]["doc_number"]: r for r in rep["results"]}
    assert (by["SUP-1"]["status"], by["SUP-1"]["ims"], by["SUP-1"]["bill"]["review_id"]) == ("matched", "accept", review)
    assert by["SUP-1"]["bill"]["amounts"]["tax"] == "54.00"
    assert (by["CN-1"]["status"], by["CN-1"]["ims"], by["CN-1"]["bill"]["kind"]) == ("matched", "accept_credit", "credit")
    assert (by["SUP-9"]["status"], by["SUP-9"]["ims"]) == ("only_in_2b", "no_ims_rcm")
    assert by["DL-78"]["status"] == "itc_not_available"
    assert rep["counts"] == {"matched": 2, "need_a_look": 5, "only_in_2b": 4, "missing": 0}
    assert rep["missing"] == [] and rep["at_risk"] == "0"
    data = pg.owner.connect().execute(text(
        "select data from platform.audit_log where action like 'imports.gstr2b_file%'")).scalars().all()
    assert SUPPLIER not in str(data) and OWN not in str(data) and "SUP-1" not in str(data)


def test_a_bill_not_in_gstr2b_is_at_risk(on):
    pg, biz, _ = on
    a_bill(on)
    d = json.loads(doc())
    d["data"]["docdata"]["b2b"][0]["inv"].pop(0)  # the supplier did not report SUP-1
    upload(on, json.dumps(d).encode())
    rep = get(pg, f"/api/v1/b/{biz}/gstr2b/periods/2026-07").json()
    assert [b["number"] for b in rep["missing"]] == ["SUP-1"] and rep["at_risk"] == "54.00"


def test_refused_files(on):
    pg, biz, _ = on
    assert upload(on, b"not json")["reject_reason"] == "not_json"
    got = upload(on, doc(gstin="27AAPFU0939F1ZS"))
    assert (got["status"], got["reject_reason"]) == ("rejected", "other_gstin")
    assert "another GSTIN" in got["reject_message"] and "27AAPFU0939F1ZS" not in got["reject_message"]
    assert upload(on, doc(rtnprd="2026-07"))["reject_reason"] == "not_gstr2b"
    assert upload(on, doc())["status"] == "read"
    assert upload(on, doc())["reject_reason"] == "already_uploaded"
    r = post(pg, f"/api/v1/b/{biz}/gstr2b/files", {"file_name": "gstr2b.xlsx", "size_bytes": 10}, key="k1")
    assert (r.status_code, r.json()["error"]["code"]) == (422, "file_type_not_allowed")
    r = post(pg, f"/api/v1/b/{biz}/gstr2b/files", {"file_name": "g.json", "size_bytes": 10 ** 9}, key="k2")
    assert (r.status_code, r.json()["error"]["code"]) == (422, "file_too_large")
    assert get(pg, f"/api/v1/b/{biz}/gstr2b/periods/2026-13").status_code == 404
    assert get(pg, f"/api/v1/b/{biz}/gstr2b/periods/2026-06").status_code == 404
    files = get(pg, f"/api/v1/b/{biz}/gstr2b").json()["files"]
    assert [f["status"] for f in files].count("rejected") == 4


def test_a_second_upload_for_a_period_replaces_it_and_both_are_kept(on):
    pg, biz, _ = on
    first = upload(on, doc())
    second = upload(on, doc(gendt="20-08-2026"))  # a recomputed GSTR-2B
    assert second["status"] == "read"
    (p,) = get(pg, f"/api/v1/b/{biz}/gstr2b").json()["periods"]
    assert (p["file"]["id"], p["replaced"]) == (second["id"], 1)
    rep = get(pg, f"/api/v1/b/{biz}/gstr2b/periods/2026-07").json()
    assert rep["file"]["id"] == second["id"] and [f["id"] for f in rep["replaced"]] == [first["id"]]
    assert scalar(pg.owner, "select count(*) from imports.gstr2b_records") == 14
    with pytest.raises(Exception, match="insert-only"):
        with pg.owner.begin() as c:
            c.execute(text("update imports.gstr2b_records set igst = 0"))


def test_roles(on):
    pg, biz, _ = on
    f = upload(on, doc(), sub="adam")  # an admin uploads
    assert f["status"] == "read"
    assert get(pg, f"/api/v1/b/{biz}/gstr2b/periods/2026-07", sub="cathy").status_code == 200  # the CA reads
    assert post(pg, f"/api/v1/b/{biz}/gstr2b/files", {"file_name": "a.json", "size_bytes": 10}, sub="cathy").status_code == 404
    for path in ("gstr2b", "gstr2b/periods/2026-07", f"gstr2b/files/{f['id']}"):
        assert get(pg, f"/api/v1/b/{biz}/{path}", sub="bill").status_code == 404  # billing sees nothing


def test_another_business_sees_nothing(on):
    pg, biz, _ = on
    a_bill(on)
    f = upload(on, doc())
    other = new_business(pg, "bob")
    assert get(pg, f"/api/v1/b/{other}/gstr2b/files/{f['id']}", sub="bob").status_code == 404
    assert get(pg, f"/api/v1/b/{other}/gstr2b/periods/2026-07", sub="bob").status_code == 404
    assert get(pg, f"/api/v1/b/{other}/gstr2b", sub="bob").json() == {"periods": [], "files": []}
    assert post(pg, f"/api/v1/b/{other}/gstr2b/files/{f['id']}/complete", sub="bob").status_code == 404
    assert get(pg, f"/api/v1/b/{biz}/gstr2b/periods/2026-07", sub="bob").status_code == 404


def test_retries_give_the_same_file_and_job_and_a_redelivered_read_changes_nothing(on):
    pg, biz, queue = on
    content = doc()
    body = {"file_name": "gstr2b.json", "size_bytes": len(content)}
    first = post(pg, f"/api/v1/b/{biz}/gstr2b/files", body, key="same-key")
    again = post(pg, f"/api/v1/b/{biz}/gstr2b/files", body, key="same-key")
    assert first.status_code == 201 and again.json()["file_id"] == first.json()["file_id"]
    file_id = first.json()["file_id"]
    up = first.json()["upload"]
    assert pg.client.post(up["url"], data=up["fields"], files={"file": ("gstr2b.json", content, "application/json")}).status_code == 204
    one = post(pg, f"/api/v1/b/{biz}/gstr2b/files/{file_id}/complete").json()["job_id"]
    two = post(pg, f"/api/v1/b/{biz}/gstr2b/files/{file_id}/complete").json()["job_id"]
    assert one == two
    run_jobs(on)
    assert get(pg, f"/api/v1/b/{biz}/gstr2b/files/{file_id}").json()["status"] == "read"
    assert post(pg, f"/api/v1/b/{biz}/gstr2b/files/{file_id}/complete").json()["job_id"] == one  # read: unchanged
    queue.send({"type": "job.run", "job_id": one})  # the queue delivers the same job again
    assert run_jobs(on) == ["skipped"]  # a finished job is not run again
    assert get(pg, f"/api/v1/b/{biz}/gstr2b/files/{file_id}").json()["status"] == "read"
    assert scalar(pg.owner, "select count(*) from imports.gstr2b_records") == 7
