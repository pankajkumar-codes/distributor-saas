"""A quarterly (QRMP) filer's live documents in its returns (#482, #483): a B2B invoice and a credit note dated in an IFF
month are assigned to that month's IFF. The IFF lists them with no false "something is wrong on our side" blocks, and
the quarterly GSTR-1 carries them in its B2B and CDNR tables until the IFF is marked filed, warning that it does (C-19).

Made-up data. Skipped unless PG_ADMIN_URL points at a disposable server.
"""

import uuid
from datetime import datetime

import pytest
from sqlalchemy import text

from .conftest import PG_ADMIN_URL, as_user, user_id
from .test_credit_notes_postgres import note, state
from .test_finalize_live_postgres import flip_live
from .test_finalize_postgres import fin, ready_draft, shop, switch  # noqa: F401

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")


def _clock(y, m, d):
    from app import api as app_api
    from platform_common.clock import IST, FrozenClock, get_clock

    app_api.app.dependency_overrides[get_clock] = lambda: FrozenClock(datetime(y, m, d, 12, 0, tzinfo=IST))


@pytest.fixture()
def qrmp(shop, tmp_path):  # noqa: F811
    from platform_common.storage import LocalObjectStore, set_store

    set_store(LocalObjectStore(tmp_path))  # marking an IFF filed now stores its file with the lock snapshot (#870)
    pg, biz, _ = shop
    _clock(2026, 11, 15)
    switch(pg, True)
    flip_live(pg, True)
    r = pg.client.post(f"/api/v1/b/{biz}/filing-profile/frequency",
                       json={"frequency": "quarterly", "effective_from": "2026-10-01"},
                       headers={**as_user("alice"), "Idempotency-Key": uuid.uuid4().hex})  # fmt: skip
    assert r.status_code in (200, 201), r.text
    with pg.owner.connect() as c:
        for kind, prefix in (("invoice", "INV"), ("credit_note", "CN")):
            c.execute(text("insert into business.series_settings (business_id, kind, prefix, width, practice_mode, updated_by)"
                           " values (:b, :k, :p, 6, false, :u)"),
                      {"b": biz, "k": kind, "p": prefix, "u": user_id(pg.owner, "alice")})  # fmt: skip
    yield pg, biz
    flip_live(pg, False)
    set_store(None)


def get(pg, biz, path):
    r = pg.client.get(f"/api/v1/b/{biz}{path}", headers=as_user("alice"))
    assert r.status_code == 200, r.text
    return r.json()


def instances(pg, biz):
    rows = get(pg, biz, "/returns?fy=2026-27")["returns"]
    return {(x["form"], x["period"]): x["instance_id"] for x in rows}


def numbers(pg, biz, inst, section, key):
    return sorted(r[key] for r in get(pg, biz, f"/returns/{inst}/sections/{section}")["rows"])


def codes(ret):
    return sorted({f["code"] for f in ret["findings"]})


def test_an_iff_month_is_usable_and_the_quarter_carries_it_until_the_iff_is_filed(qrmp):
    pg, biz = qrmp
    r = fin(pg, biz, ready_draft(pg, biz))  # a registered buyer: B2B, dated 15 Nov, so November's IFF
    assert r.status_code == 200, r.text
    inv = r.json()
    assert inv["supply_class"] == "B2B" and not inv["is_practice"]
    line = state(pg, biz, inv["id"]).json()["lines"][0]["original_line_id"]
    cn = note(pg, biz, inv["id"], {"reason": "goods_returned", "stock_treatment": "restock",
                                   "lines": [{"original_line_id": line, "quantity": "1"}]})  # fmt: skip
    assert cn.status_code == 201, cn.text
    cn = cn.json()
    ids = instances(pg, biz)
    iff, quarter = ids[("IFF", "2026-11")], ids[("GSTR1", "2026-Q3")]

    # #482: the IFF has its B2B invoice and note, no Table 12 to reconcile, and no "something is wrong on our side" block.
    ret = get(pg, biz, f"/returns/{iff}")
    assert "C-07" not in codes(ret) and "C-09" not in codes(ret)
    assert all(v in ("0", "0.00") for v in ret["totals"]["gap"].values())
    assert [f["level"] for f in ret["findings"] if f["level"] == "block"] == []
    assert numbers(pg, biz, iff, "b2b", "invoice_number") == [inv["doc_number"]]
    assert numbers(pg, biz, iff, "cdnr", "note_number") == [cn["doc_number"]]

    # #483: while the IFF is not marked filed, the quarter carries its lines in Tables 4A and 9B, and says so (C-19).
    ret = get(pg, biz, f"/returns/{quarter}")
    assert numbers(pg, biz, quarter, "b2b", "invoice_number") == [inv["doc_number"]]
    assert numbers(pg, biz, quarter, "cdnr", "note_number") == [cn["doc_number"]]
    assert all(v in ("0", "0.00") for v in ret["totals"]["gap"].values())
    [c19] = [f for f in ret["findings"] if f["code"] == "C-19"]
    assert c19["level"] == "warn" and "Nov 2026" in c19["message"]
    assert sorted(c19["source_refs"]) == sorted([inv["doc_number"], cn["doc_number"]])
    liability = ret["totals"]["liability"]

    # Once the IFF is marked filed, its lines leave the quarter's tables but still count in its liability and Table 12.
    _clock(2026, 12, 10)
    r = pg.client.post(f"/api/v1/b/{biz}/returns/{iff}/filed", headers=as_user("alice"),
                       json={"filed_on": "2026-12-10", "arn": "AA191226000001X",
                             "accept_changed": {"reason": "filed on the portal from my own records"}})  # fmt: skip
    assert r.status_code == 200, r.text
    ret = get(pg, biz, f"/returns/{quarter}")
    assert numbers(pg, biz, quarter, "b2b", "invoice_number") == []
    assert numbers(pg, biz, quarter, "cdnr", "note_number") == []
    assert "C-19" not in codes(ret)
    assert ret["totals"]["liability"] == liability
    assert all(v in ("0", "0.00") for v in ret["totals"]["gap"].values())


def post(pg, biz, path, body, sub="alice"):
    return pg.client.post(f"/api/v1/b/{biz}{path}", json=body, headers=as_user(sub))


def test_a_submitted_iff_keeps_its_documents_and_blocks_the_quarter_until_it_is_filed(qrmp):
    """#489 (D-122, the CA's answer to OQ-IFF-2): an IFF submitted on the portal and not filed can still be filed and must
    be. Its documents stay out of the quarter's tables, C-19 does not apply and C-20 blocks the quarter until it is filed."""
    pg, biz = qrmp
    inv = fin(pg, biz, ready_draft(pg, biz)).json()  # B2B dated 15 Nov: November's IFF
    line = state(pg, biz, inv["id"]).json()["lines"][0]["original_line_id"]
    cn = note(pg, biz, inv["id"], {"reason": "goods_returned", "stock_treatment": "restock",
                                   "lines": [{"original_line_id": line, "quantity": "1"}]}).json()  # fmt: skip
    ids = instances(pg, biz)
    iff, quarter = ids[("IFF", "2026-11")], ids[("GSTR1", "2026-Q3")]
    before = get(pg, biz, f"/returns/{quarter}")
    liability = before["totals"]["liability"]
    assert "C-19" in codes(before)

    # Refusals: not an IFF, a date in the future, before the month ends, after the due date (13 Dec), and roles.
    _clock(2026, 12, 10)
    assert post(pg, biz, f"/returns/{quarter}/submitted", {"submitted_on": "2026-12-10"}).json()["error"]["code"] == "not_iff"
    for on, code in (("2026-12-11", "submitted_on_future"), ("2026-11-20", "submitted_on_before_period")):
        r = post(pg, biz, f"/returns/{iff}/submitted", {"submitted_on": on})
        assert r.status_code == 422 and r.json()["error"]["code"] == code, r.text
    _clock(2026, 12, 20)
    r = post(pg, biz, f"/returns/{iff}/submitted", {"submitted_on": "2026-12-14"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "submitted_on_after_due", r.text
    assert post(pg, biz, f"/returns/{iff}/submitted", {"submitted_on": "2026-12-10"}, sub="bill").status_code in (403, 404)
    assert post(pg, biz, f"/returns/{iff}/submitted/clear", {"reason": "x"}).json()["error"]["code"] == "not_submitted"

    # Submitted on 10 Dec (by the CA): the quarter leaves the IFF's documents out, keeps the liability, and is blocked.
    r = post(pg, biz, f"/returns/{iff}/submitted", {"submitted_on": "2026-12-10"}, sub="cathy")
    assert r.status_code == 200 and r.json() == {"submitted_on": "2026-12-10"}, r.text
    assert post(pg, biz, f"/returns/{iff}/submitted", {"submitted_on": "2026-12-10"}).json()["error"]["code"] == "already_submitted"
    listed = {x["instance_id"]: x for x in get(pg, biz, "/returns?fy=2026-27")["returns"]}
    assert listed[iff]["submitted_on"] == "2026-12-10" and listed[iff]["status"] == "open"
    ret = get(pg, biz, f"/returns/{quarter}")
    assert numbers(pg, biz, quarter, "b2b", "invoice_number") == []
    assert numbers(pg, biz, quarter, "cdnr", "note_number") == []
    assert ret["totals"]["liability"] == liability
    assert all(v in ("0", "0.00") for v in ret["totals"]["gap"].values())
    assert ret["fingerprint"] != before["fingerprint"]
    assert "C-19" not in codes(ret)
    [c20] = [f for f in ret["findings"] if f["code"] == "C-20"]
    assert c20["level"] == "block" and "Nov 2026" in c20["message"]
    assert sorted(c20["source_refs"]) == sorted([inv["doc_number"], cn["doc_number"]])
    assert ret["export"]["ready"] is False and "blocks" in [x["code"] for x in ret["export"]["reasons"]]
    # The IFF itself is unchanged: it still lists its documents.
    assert numbers(pg, biz, iff, "b2b", "invoice_number") == [inv["doc_number"]]

    # Taken back by mistake: a reason is needed, then the quarter carries them again with C-19.
    r = post(pg, biz, f"/returns/{iff}/submitted/clear", {"reason": " "})
    assert r.status_code == 422 and r.json()["error"]["code"] == "reason_required", r.text
    r = post(pg, biz, f"/returns/{iff}/submitted/clear", {"reason": "marked the wrong month"})
    assert r.status_code == 200 and r.json() == {"submitted_on": None}, r.text
    ret = get(pg, biz, f"/returns/{quarter}")
    assert numbers(pg, biz, quarter, "b2b", "invoice_number") == [inv["doc_number"]]
    assert "C-19" in codes(ret) and "C-20" not in codes(ret)

    # Submitted again, then filed late on 20 Dec: C-20 goes, the documents stay out, the liability is the same.
    assert post(pg, biz, f"/returns/{iff}/submitted", {"submitted_on": "2026-12-12"}).status_code == 200
    r = pg.client.post(f"/api/v1/b/{biz}/returns/{iff}/filed", headers=as_user("alice"),
                       json={"filed_on": "2026-12-20", "arn": "AA191226000002X",
                             "accept_changed": {"reason": "filed on the portal from my own records"}})  # fmt: skip
    assert r.status_code == 200, r.text
    ret = get(pg, biz, f"/returns/{quarter}")
    assert "C-20" not in codes(ret) and "C-19" not in codes(ret)
    assert numbers(pg, biz, quarter, "b2b", "invoice_number") == []
    assert ret["totals"]["liability"] == liability
    assert post(pg, biz, f"/returns/{iff}/submitted/clear", {"reason": "x"}).json()["error"]["code"] == "period_not_open"
    with pg.owner.connect() as c:
        kinds = c.execute(text("select kind from filing.instance_events where instance_id = :i order by at"),
                          {"i": iff}).scalars().all()  # fmt: skip
        actions = c.execute(text("select action from platform.audit_log where target_id = :i order by at"),
                            {"i": iff}).scalars().all()  # fmt: skip
    assert kinds == ["submitted", "submission_cleared", "submitted", "filed"]
    assert actions.count("returns.iff_submitted") == 2 and "returns.iff_submission_cleared" in actions


def test_another_business_cannot_mark_an_iff_submitted(qrmp, shop):  # noqa: F811
    pg, biz = qrmp
    other = shop[2]
    iff = instances(pg, biz)[("IFF", "2026-11")]
    _clock(2026, 12, 10)
    r = pg.client.post(f"/api/v1/b/{other}/returns/{iff}/submitted", json={"submitted_on": "2026-12-10"},
                       headers=as_user("bob"))  # fmt: skip
    assert r.status_code == 404, r.text


def test_before_the_iff_due_date_the_quarter_labels_that_months_documents_as_provisional(qrmp):
    """#507, the CA's answer to OQ-IFF-2: while the IFF can still be filed, the quarter shows its documents with "will be
    included unless you file the IFF for <month> by <date>". After the due date they are simply in the quarter."""
    pg, biz = qrmp
    inv = fin(pg, biz, ready_draft(pg, biz)).json()  # 15 Nov: November's IFF, due 13 Dec
    line = state(pg, biz, inv["id"]).json()["lines"][0]["original_line_id"]
    cn = note(pg, biz, inv["id"], {"reason": "goods_returned", "stock_treatment": "restock",
                                   "lines": [{"original_line_id": line, "quantity": "1"}]}).json()  # fmt: skip
    ids = instances(pg, biz)
    iff, quarter = ids[("IFF", "2026-11")], ids[("GSTR1", "2026-Q3")]

    [p] = get(pg, biz, f"/returns/{quarter}")["provisional"]
    assert p["period_label"] == "Nov 2026" and p["iff_due_date"] == "2026-12-13"
    assert sorted(p["documents"]) == sorted([inv["doc_number"], cn["doc_number"]])
    assert p["message"] == "Will be included in this quarterly return unless you file the IFF for Nov 2026 by 13-Dec-2026."
    assert get(pg, biz, f"/returns/{quarter}/sections/b2b")["provisional"] == [p]
    assert get(pg, biz, f"/returns/{quarter}/sections/cdnr")["provisional"] == [p]
    assert get(pg, biz, f"/returns/{quarter}/sections/hsn_b2b")["provisional"] == []
    assert get(pg, biz, f"/returns/{iff}")["provisional"] == []  # the IFF itself has nothing provisional

    _clock(2026, 12, 13)  # the due date itself: still provisional
    assert len(get(pg, biz, f"/returns/{quarter}")["provisional"]) == 1
    _clock(2026, 12, 14)  # past it: the IFF can't be filed any more, so the documents are simply in the quarter
    ret = get(pg, biz, f"/returns/{quarter}")
    assert ret["provisional"] == [] and "C-19" in codes(ret)
    assert numbers(pg, biz, quarter, "b2b", "invoice_number") == [inv["doc_number"]]

    _clock(2026, 12, 10)  # submitted on the portal: out of the quarter, so nothing provisional either (#489)
    assert post(pg, biz, f"/returns/{iff}/submitted", {"submitted_on": "2026-12-10"}).status_code == 200
    assert get(pg, biz, f"/returns/{quarter}")["provisional"] == []
