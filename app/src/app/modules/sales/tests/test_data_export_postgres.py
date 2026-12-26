"""Download all your data (issue #699): the ZIP, the owner-only rule, tenant scoping, the switch, and the
missing-PDF path. The routes live in app.account; they are driven here over HTTP because this is the suite that
can issue a real invoice.

Made-up data. Skipped unless PG_ADMIN_URL points at a disposable server.
"""

import csv
import io
import uuid
import zipfile

import pytest
from sqlalchemy import text

from platform_common import jobs, render
from platform_common.queue import FakeQueue, set_queue
from platform_common.storage import LocalObjectStore, set_store

from .conftest import PG_ADMIN_URL, new_business, seed_member
from .test_drafts_api_postgres import h
from .test_finalize_postgres import fin, ready_draft, switch

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")


def _export_switch(pg, on: bool):
    with pg.owner.connect() as c:
        c.execute(text("update refdata.values set value = :v where key = 'account.data_export.enabled'"),
                  {"v": "true" if on else "false"})
        c.execute(text("insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)"
                       " values (:i, 'test', '{}', 0, 0, 1)"), {"i": uuid.uuid4()})


@pytest.fixture()
def shop(pg, tmp_path):
    jobs_q, render_q, store = FakeQueue(), FakeQueue(), LocalObjectStore(tmp_path)
    set_queue(jobs_q)
    render.set_render_queue(render_q)
    set_store(store)
    biz = new_business(pg, "alice")
    seed_member(pg, biz, "adam", "admin")
    seed_member(pg, biz, "cathy", "ca")
    other = new_business(pg, "bob")
    switch(pg, True)
    _export_switch(pg, True)
    try:
        yield pg, biz, other, jobs_q, store
    finally:
        _export_switch(pg, False)
        switch(pg, False)
        set_queue(None)
        render.set_render_queue(None)
        set_store(None)


def _start(pg, biz, sub="alice"):
    return pg.client.post(f"/api/v1/b/{biz}/data-exports", headers={**h(sub), "idempotency-key": str(uuid.uuid4())})


def _status(pg, biz, job_id=None, sub="alice"):
    return pg.client.get(f"/api/v1/b/{biz}/data-exports/{job_id or 'latest'}", headers=h(sub))


def _zip(store, biz, job_id) -> zipfile.ZipFile:
    return zipfile.ZipFile(io.BytesIO(store.get_bytes(biz, f"data-exports/b/{biz}/{job_id}/kartaa-data.zip")))


def _csv(z: zipfile.ZipFile, path: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(z.read(path).decode("utf-8-sig"))))


def _issue(pg, biz, sub="alice") -> dict:
    r = fin(pg, biz, ready_draft(pg, biz, sub=sub), sub=sub)
    assert r.status_code == 200, r.text
    return r.json()


def test_the_zip_holds_the_business_data_and_only_this_business(shop):
    pg, biz, other, jobs_q, store = shop
    doc = _issue(pg, biz)
    _issue(pg, other, "bob")  # bob's invoice must not appear
    for b_, sub, subject in ((biz, "alice", "Finalise fails"), (other, "bob", "Bob's problem")):  # issue #812
        r = pg.client.post(f"/api/v1/b/{b_}/support/requests", headers={**h(sub), "Idempotency-Key": uuid.uuid4().hex},
                           json={"category": "invoices", "category_label": "Invoices", "subject": subject, "message": "Help"})
        assert r.status_code == 201, r.text
    assert _status(pg, biz).json()["status"] == "none"

    r = _start(pg, biz)
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    assert _status(pg, biz, job_id).json()["status"] == "preparing"
    assert _start(pg, biz).json()["job_id"] == job_id  # asking again while it is made joins it
    with pg.owner.connect() as c:
        rows = c.execute(text("select user_id, target_id from platform.audit_log where action = 'business.data_export'")).all()
    assert len(rows) == 1 and rows[0].target_id == biz

    jobs_q.drain(jobs.handle_message)
    ready = _status(pg, biz, job_id).json()
    assert ready["status"] == "ready" and ready["url"] and ready["size_bytes"] > 0
    assert ready["pdfs_waiting"] == 1  # no PDF had been asked for, so the export asked for one
    assert _status(pg, biz).json()["job_id"] == job_id

    z = _zip(store, biz, uuid.UUID(job_id))
    names = set(z.namelist())
    assert {"README.txt", "business/profiles.csv", "catalog/products.csv", "catalog/customers.csv",
            "sales/documents.csv", "sales/document_lines.csv", "returns/return_instances.csv",
            "uploads/purchase_reviews.csv", "team/members.csv", "team/audit-log.csv"} <= names
    docs = _csv(z, "sales/documents.csv")
    assert [d["id"] for d in docs] == [doc["id"]]
    assert {d["business_id"] for d in _csv(z, "business/profiles.csv")} == {str(biz)}
    assert sorted(m["role"] for m in _csv(z, "team/members.csv")) == ["admin", "ca", "owner"]
    assert "image" not in z.read("business/logos.csv").decode("utf-8-sig").splitlines()[0].split(",")
    assert "PDFs were still being made" in z.read("README.txt").decode()
    support = _csv(z, "support/requests.csv")  # issue #812: this business's requests only, one row per message
    assert [(r["subject"], r["message"], r["category"]) for r in support] == [("Finalise fails", "Help", "Invoices")]


def test_a_ready_pdf_is_copied_in_and_a_second_export_picks_up_the_missing_one(shop):
    pg, biz, _, jobs_q, store = shop
    doc = _issue(pg, biz)
    _start(pg, biz)
    jobs_q.drain(jobs.handle_message)  # the export, then the PDF job it asked for
    with pg.owner.connect() as c:
        render_id = c.execute(text("select id from platform.jobs where type = 'sales.document_pdf'")).scalar_one()
    store.put(biz, render.document_key(biz, render_id), b"%PDF-1.7 test", "application/pdf")

    again = _start(pg, biz).json()["job_id"]
    jobs_q.drain(jobs.handle_message)
    out = _status(pg, biz, again).json()
    assert out["status"] == "ready" and out["pdfs_waiting"] == 0
    z = _zip(store, biz, uuid.UUID(again))
    [pdf] = [n for n in z.namelist() if n.startswith("sales/pdf/")]
    assert doc["doc_number"].replace("/", "-") in pdf and pdf.startswith("sales/pdf/") and "practice-invoice" in pdf
    assert z.read(pdf) == b"%PDF-1.7 test"


@pytest.mark.parametrize("sub", ["adam", "cathy", "bob"])
def test_only_the_owner_may_export(shop, sub):
    pg, biz, _, _, _ = shop
    assert _start(pg, biz, sub).status_code == 404
    assert _status(pg, biz, sub=sub).status_code == 404


def test_another_business_job_id_is_a_404(shop):
    pg, biz, other, jobs_q, _ = shop
    theirs = _start(pg, other, "bob").json()["job_id"]
    assert _status(pg, biz, theirs).status_code == 404


def test_every_route_is_a_404_while_the_switch_is_off(shop):
    pg, biz, _, _, _ = shop
    job_id = _start(pg, biz).json()["job_id"]
    _export_switch(pg, False)
    assert _start(pg, biz).status_code == 404
    assert _status(pg, biz).status_code == 404
    assert _status(pg, biz, job_id).status_code == 404


def test_a_job_whose_owner_lost_the_role_fails_not_allowed(shop):
    pg, biz, _, jobs_q, store = shop
    job_id = _start(pg, biz).json()["job_id"]
    with pg.owner.connect() as c:
        c.execute(text("alter table identity.memberships disable trigger user"))
        c.execute(text("update identity.memberships set role = 'admin' where business_id = :b and user_id = (select id from identity.users where cognito_sub = 'alice')"),
                  {"b": biz})
        c.execute(text("alter table identity.memberships enable trigger user"))
    jobs_q.drain(jobs.handle_message)
    with pg.owner.connect() as c:
        row = c.execute(text("select status, error_code from platform.jobs where id = :j"), {"j": job_id}).one()
    assert tuple(row) == ("failed", "not_allowed")
    assert store.head(biz, f"data-exports/b/{biz}/{job_id}/kartaa-data.zip") is None
