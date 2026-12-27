"""Annual return (GSTR-9) on PostgreSQL (#706): the switch, the worksheet from filed returns, outcomes, tenant and role.

The GSTR-1 snapshots are written the way a lock writes them and the GSTR-3B worksheets are seeded; what is real is the
routes, the table, its constraints and insert-only guard, the audit rows and row-level security.
"""

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from platform_common.storage import LocalObjectStore, set_store

from .conftest import PG_ADMIN_URL, as_user, new_business, scalar, seed_member
from .test_periods_postgres import choose, lock
from .test_snapshots_postgres import write

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")
FY = "2026-27"


def switch(pg, on: bool):
    """Flips the switch as test setup, with a refdata.loads row so the app reloads its refdata snapshot."""
    with pg.owner.begin() as c:
        c.execute(text("update refdata.values set value = :v where key = 'filing.gstr9.enabled'"),
                  {"v": "true" if on else "false"})  # fmt: skip
        c.execute(text("insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)"
                       " values (:i, 'test', '{}', 0, 0, 1)"), {"i": uuid.uuid4()})  # fmt: skip


def at(pg, when: datetime):
    from app import api as app_api
    from platform_common.clock import FrozenClock, get_clock

    app_api.app.dependency_overrides[get_clock] = lambda: FrozenClock(when)


def returns(pg, b):
    r = pg.client.get(f"/api/v1/b/{b}/returns", params={"fy": FY}, headers=as_user("alice"))
    assert r.status_code == 200, r.text
    return {(x["form"], x["period"]): uuid.UUID(x["instance_id"]) for x in r.json()["returns"]}


def seed_worksheet(pg, b, inst, entries):
    outward = {"taxable": {"taxable_value": "1100.00", "igst": "10.00", "cgst": "81.00", "sgst": "81.00", "cess": "0.00"},
               "taxable_refs": [], "inter_state": [], "zero_rate_rows": 0, "inter_state_taxable": "0",
               "inter_state_igst": "0"}  # fmt: skip
    with pg.owner.begin() as c:
        c.execute(text("insert into filing.worksheet_versions (id, business_id, instance_id, version, build_fingerprint,"
                       " outward) values (:i, :b, :n, 1, :fp, cast(:o as jsonb))"),
                  {"i": uuid.uuid4(), "b": b, "n": inst, "fp": "a" * 64, "o": json.dumps(outward)})  # fmt: skip
        if entries:
            c.execute(text("insert into filing.worksheet_entries (id, business_id, instance_id, seq, entry)"
                           " values (:i, :b, :n, 1, cast(:e as jsonb))"),
                      {"i": uuid.uuid4(), "b": b, "n": inst, "e": json.dumps(entries)})  # fmt: skip


@pytest.fixture()
def year(pg, tmp_path):
    """Alice's monthly business in April 2027, with October 2026 filed (GSTR-1 and GSTR-3B), November's GSTR-1 filed and
    its GSTR-3B filed with no worksheet, and the switch on."""
    from platform_common.clock import IST

    at(pg, datetime(2026, 11, 15, 12, 0, tzinfo=IST))
    b = new_business(pg, "alice")
    choose(pg, b, "monthly")
    at(pg, datetime(2027, 4, 20, 12, 0, tzinfo=IST))
    r = returns(pg, b)
    for period in ("2026-10", "2026-11"):
        write(pg, b, r[("GSTR1", period)], purpose="lock")
        lock(pg, b, r[("GSTR1", period)])
    seed_worksheet(pg, b, r[("GSTR3B", "2026-10")], {"t4a.other.igst": "50.00", "t4b.rev_other.cgst": "1.50",
                                                     "t4b.rev_other.sgst": "1.50", "t3_1.d.igst": "25.00"})  # fmt: skip
    lock(pg, b, r[("GSTR3B", "2026-10")])
    lock(pg, b, r[("GSTR3B", "2026-11")])
    switch(pg, True)
    set_store(LocalObjectStore(tmp_path / "objects"))  # the year page counts the year's uploaded files
    try:
        yield pg, b
    finally:
        set_store(None)
        switch(pg, False)


def url(b, tail=""):
    return f"/api/v1/b/{b}/annual-returns{tail}"


def get(pg, b, tail="", sub="alice"):
    return pg.client.get(url(b, tail), headers=as_user(sub))


def post(pg, b, tail, body=None, sub="alice"):
    return pg.client.post(url(b, tail), json=body, headers={**as_user(sub), "Idempotency-Key": uuid.uuid4().hex})


def code(r):
    return r.json()["error"]["code"]


def line(detail, c):
    return next(x for x in detail["worksheet"]["lines"] if x["code"] == c)


def test_every_route_is_a_404_while_the_switch_is_off(year):
    pg, b = year
    switch(pg, False)
    assert get(pg, b, f"/{FY}/excel").status_code == 404
    assert pg.client.get("/api/v1/me/businesses", headers=as_user("alice")).json()["features"]["annual_return"] is False
    assert scalar(pg.owner, "select value from refdata.values where key = 'filing.gstr9.enabled'") == "false"
    assert get(pg, b).status_code == 404
    assert get(pg, b, f"/{FY}").status_code == 404
    assert post(pg, b, f"/{FY}/turnover", {"band": "up_to_limit"}).status_code == 404
    assert post(pg, b, f"/{FY}/filed", {"filed_on": "2027-04-10", "arn": "AA1"}).status_code == 404
    assert post(pg, b, f"/{FY}/not-required").status_code == 404
    assert post(pg, b, f"/{FY}/reopen", {"reason": "x"}).status_code == 404
    assert scalar(pg.owner, "select count(*) from filing.annual_return_events") == 0


def test_the_years_are_listed_with_due_dates_and_filed_counts(year):
    pg, b = year
    r = get(pg, b)
    assert r.status_code == 200, r.text
    years = r.json()["years"]
    assert [y["fy"] for y in years] == ["2027-28", "2026-27"]
    y = years[1]
    assert (y["year_start"], y["year_end"], y["year_over"]) == ("2026-04-01", "2027-03-31", True)
    assert (y["due_date"], y["due_date_confirmed"]) == ("2027-12-31", True)
    assert (y["returns_filed"], y["returns_expected"], y["outcome"]) == (4, 24, None)
    assert years[0]["year_over"] is False and years[0]["due_date"] == "2028-12-31"


def test_an_extension_row_moves_the_due_date_and_one_state_wins(year):
    pg, b = year
    def extend(key, value):
        with pg.owner.begin() as c:
            load = uuid.uuid4()
            c.execute(text("insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)"
                           " values (:i, 'test', '{}', 1, 0, 0)"), {"i": load})  # fmt: skip
            c.execute(text("insert into refdata.values (key, value, type, kind, valid_from, source_url, source_title,"
                           " last_checked, status, loaded_from) values (:k, :v, 'text', 'tax', '2027-12-20',"
                           " 'https://example.org/n', 'test', '2027-12-20', 'provisional', :l)"),
                      {"k": key, "v": value, "l": load})  # fmt: skip

    extend("annual.gstr9.due.extension.fy2026_27", "2028-01-31")
    y = get(pg, b, f"/{FY}").json()
    assert (y["due_date"], y["due_date_confirmed"]) == ("2028-01-31", False)
    extend("annual.gstr9.due.extension.fy2026_27.state_19", "2028-02-15")
    assert get(pg, b, f"/{FY}").json()["due_date"] == "2028-02-15"
    assert get(pg, b, "/2027-28").json()["due_date"] == "2028-12-31"


def test_the_worksheet_adds_only_filed_returns_and_lists_what_is_left_out(year):
    pg, b = year
    r = get(pg, b, f"/{FY}")
    assert r.status_code == 200, r.text
    d = r.json()
    ws = d["worksheet"]
    assert (ws["mapping_status"], ws["gstr1_counted"], ws["gstr3b_counted"]) == ("provisional", 2, 1)
    assert ws["gstr3b_without_worksheet"] == ["Nov 2026"]
    # two months of: B2B 1000 (CGST 90, SGST 90), B2CS 200 (IGST 10), credit note to a registered buyer 100 (9 + 9)
    assert (line(d, "4B")["taxable_value"], line(d, "4B")["cgst"], line(d, "4B")["returns"]) == ("2000.00", "180.00", 2)
    assert (line(d, "4A")["taxable_value"], line(d, "4A")["igst"]) == ("400.00", "20.00")
    assert (line(d, "4I")["taxable_value"], line(d, "4I")["sgst"]) == ("200.00", "18.00")
    assert line(d, "4J")["taxable_value"] == "0" and line(d, "4J")["returns"] == 0
    assert ws["held_taxable_value"] == "2200.00"
    # one GSTR-3B worksheet: ITC 50, reversal 1.50 + 1.50, payable = outward (10, 81, 81) + reverse charge 25
    assert (line(d, "6A")["taxable_value"], line(d, "6A")["igst"]) == (None, "50.00")
    assert (line(d, "7")["cgst"], line(d, "7")["sgst"]) == ("1.50", "1.50")
    assert (line(d, "9")["igst"], line(d, "9")["cgst"], line(d, "9")["sgst"]) == ("35.00", "81.00", "81.00")
    hsn = {(h["hsn"], h["uqc"]): h for h in ws["hsn"]}
    assert sum(float(h["taxable_value"]) for h in ws["hsn"]) == 2200.0 and len(hsn) == 2
    assert [t["tables"] for t in ws["not_built"]][:2] == ["4C to 4G", "4K, 4L"]
    months = {m["label"]: (m["gstr1"], m["gstr3b"]) for m in d["months"]}
    assert months["Apr 2026"] == ("not_in_kartaa", "not_in_kartaa")
    assert months["Oct 2026"] == ("filed", "filed") and months["Dec 2026"] == ("not_filed", "not_filed")
    assert "Apr 2026 is not in Kartaa" in d["not_counted"] and "Dec 2026 GSTR-1 is not marked filed" in d["not_counted"]
    assert (d["exempt_limit"], d["exempt_limit_confirmed"], d["turnover_band"]) == ("20000000", True, None)


def test_an_unlocked_return_stops_counting(year):
    pg, b = year
    r = returns(pg, b)
    lock(pg, b, r[("GSTR1", "2026-11")], "unlocked", event="unlocked")
    d = get(pg, b, f"/{FY}").json()
    assert d["worksheet"]["gstr1_counted"] == 1 and line(d, "4B")["taxable_value"] == "1000.00"
    assert "Nov 2026 GSTR-1 is not marked filed" in d["not_counted"]


def test_not_required_needs_the_turnover_answer_and_is_recorded_once(year):
    pg, b = year
    assert code(post(pg, b, f"/{FY}/not-required")) == "turnover_not_declared"
    assert post(pg, b, f"/{FY}/turnover", {"band": "above_limit"}).json()["turnover_band"] == "above_limit"
    assert code(post(pg, b, f"/{FY}/not-required")) == "turnover_not_declared"
    assert post(pg, b, f"/{FY}/turnover", {"band": "up_to_limit"}).status_code == 200
    assert post(pg, b, f"/{FY}/turnover", {"band": "up_to_limit"}).status_code == 200  # the same answer writes nothing
    assert scalar(pg.owner, "select count(*) from filing.annual_return_events") == 2
    r = post(pg, b, f"/{FY}/not-required")
    assert r.status_code == 200, r.text
    o = r.json()["outcome"]
    assert (o["kind"], o["filed_on"], o["arn"], o["returns_not_counted"]) == ("not_required", None, None, 20)
    assert code(post(pg, b, f"/{FY}/not-required")) == "outcome_recorded"
    assert code(post(pg, b, f"/{FY}/filed", {"filed_on": "2027-04-10", "arn": "AA1"})) == "outcome_recorded"
    assert code(post(pg, b, f"/{FY}/turnover", {"band": "above_limit"})) == "outcome_recorded"
    assert [e["kind"] for e in r.json()["history"]] == ["turnover_declared", "turnover_declared", "not_required"]
    acts = "select count(*) from platform.audit_log where action = :a"
    assert scalar(pg.owner, acts, a="annual_return.turnover_declared") == 2
    assert scalar(pg.owner, acts, a="annual_return.not_required") == 1
    assert get(pg, b).json()["years"][1]["outcome"]["kind"] == "not_required"


def test_filed_checks_the_date_and_the_arn_then_reopen_keeps_the_history(year):
    pg, b = year
    assert code(post(pg, b, f"/{FY}/filed", {"filed_on": "2027-03-31", "arn": "AA1"})) == "filed_on_before_year_end"
    assert code(post(pg, b, f"/{FY}/filed", {"filed_on": "2027-04-21", "arn": "AA1"})) == "filed_on_future"
    assert code(post(pg, b, f"/{FY}/filed", {"filed_on": "2027-04-10", "arn": "  "})) == "arn_invalid"
    assert code(post(pg, b, f"/{FY}/reopen", {"reason": "nothing yet"})) == "no_outcome"
    r = post(pg, b, f"/{FY}/filed", {"filed_on": "2027-04-10", "arn": " AA1904270000012 "})
    assert r.status_code == 200, r.text
    assert (r.json()["outcome"]["kind"], r.json()["outcome"]["arn"]) == ("filed", "AA1904270000012")
    assert code(post(pg, b, f"/{FY}/reopen", {"reason": " "})) == "reason_required"
    r = post(pg, b, f"/{FY}/reopen", {"reason": "Typed the wrong ARN"})
    assert r.status_code == 200 and r.json()["outcome"] is None
    assert [e["kind"] for e in r.json()["history"]] == ["filed", "reopened"]
    assert post(pg, b, f"/{FY}/filed", {"filed_on": "2027-04-11", "arn": "AA1904270000013"}).status_code == 200
    assert scalar(pg.owner, "select array_agg(seq order by seq) from filing.annual_return_events") == [1, 2, 3]
    # the audit rows carry the year and counts, never the ARN or the reason
    data = scalar(pg.owner, "select string_agg(data::text, ' ') from platform.audit_log where action like 'annual_return.%'")
    assert "AA19" not in data and "wrong" not in data and '"fy": "2026-27"' in data


def test_a_year_that_is_not_over_takes_no_answer_or_outcome(year):
    pg, b = year
    assert get(pg, b, "/2027-28").status_code == 200
    assert code(post(pg, b, "/2027-28/turnover", {"band": "up_to_limit"})) == "year_not_over"
    assert code(post(pg, b, "/2027-28/filed", {"filed_on": "2027-04-10", "arn": "AA1"})) == "filed_on_before_year_end"
    assert code(post(pg, b, "/2027-28/not-required")) == "year_not_over"


def test_a_year_that_is_not_listed_or_not_a_year_is_a_404(year):
    pg, b = year
    for fy in ("2020-21", "2028-29", "2026-28", "abc"):
        assert get(pg, b, f"/{fy}").status_code == 404, fy
        assert post(pg, b, f"/{fy}/not-required").status_code == 404, fy


def test_another_business_sees_and_changes_nothing(year):
    pg, b = year
    post(pg, b, f"/{FY}/filed", {"filed_on": "2027-04-10", "arn": "AA1"})
    other = new_business(pg, "bob")
    assert get(pg, b, sub="bob").status_code == 404
    assert get(pg, b, f"/{FY}", sub="bob").status_code == 404
    assert post(pg, b, f"/{FY}/reopen", {"reason": "not mine"}, sub="bob").status_code == 404
    d = get(pg, other, f"/{FY}", sub="bob")
    assert d.status_code == 200 and d.json()["outcome"] is None and d.json()["history"] == []
    assert d.json()["worksheet"]["gstr1_counted"] == 0 and d.json()["worksheet"]["held_taxable_value"] == "0"
    assert get(pg, b, f"/{FY}").json()["outcome"]["kind"] == "filed"


def test_roles_the_ca_reads_and_only_the_owner_reopens(year):
    pg, b = year
    seed_member(pg, b, "carol", "ca")
    seed_member(pg, b, "dave", "admin")
    assert get(pg, b, f"/{FY}", sub="carol").status_code == 200
    assert post(pg, b, f"/{FY}/filed", {"filed_on": "2027-04-10", "arn": "AA1"}, sub="dave").status_code == 200
    assert post(pg, b, f"/{FY}/reopen", {"reason": "x"}, sub="dave").status_code == 404
    assert post(pg, b, f"/{FY}/reopen", {"reason": "x"}, sub="alice").status_code == 200


def test_the_records_cannot_be_edited_or_removed(year):
    pg, b = year
    post(pg, b, f"/{FY}/filed", {"filed_on": "2027-04-10", "arn": "AA1"})
    for sql in ("update filing.annual_return_events set arn = 'X'", "delete from filing.annual_return_events",
                "truncate filing.annual_return_events"):  # fmt: skip
        with pytest.raises(DBAPIError), pg.owner.begin() as c:
            c.execute(text(sql))
    assert scalar(pg.owner, "select arn from filing.annual_return_events") == "AA1"


def test_two_writers_at_once_give_one_outcome_and_unbroken_numbers(year):
    pg, b = year

    def file_it(i):
        return post(pg, b, f"/{FY}/filed", {"filed_on": "2027-04-10", "arn": f"AA190427000001{i}"}).status_code

    with ThreadPoolExecutor(4) as ex:
        assert sorted(ex.map(file_it, range(4))) == [200, 409, 409, 409]
    assert scalar(pg.owner, "select array_agg(seq order by seq) from filing.annual_return_events") == [1]

    def answer(i):
        return post(pg, b, "/2026-27/reopen" if i == 0 else f"/{FY}/turnover", {"reason": "again"} if i == 0 else
                    {"band": "above_limit" if i % 2 else "up_to_limit"}).status_code  # fmt: skip

    assert answer(0) == 200
    with ThreadPoolExecutor(4) as ex:
        assert set(ex.map(answer, range(1, 9))) == {200}
    seqs = scalar(pg.owner, "select array_agg(seq order by seq) from filing.annual_return_events")
    assert seqs == list(range(1, len(seqs) + 1)) and len(seqs) >= 3


def test_the_worksheet_downloads_as_an_excel_file_of_the_same_figures(year, tmp_path):
    from io import BytesIO

    from openpyxl import load_workbook

    pg, b = year
    assert pg.client.get("/api/v1/me/businesses", headers=as_user("alice")).json()["features"]["annual_return"] is True
    store = LocalObjectStore(tmp_path)
    set_store(store)
    try:
        r = get(pg, b, f"/{FY}/excel")
        assert r.status_code == 200, r.text
        assert r.json()["name"] == "GSTR9_worksheet_19AAPFU0939F1ZS_2026-27.xlsx" and r.json()["url"]
        assert get(pg, b, f"/{FY}/excel", sub="bob").status_code == 404
        files = [p for p in tmp_path.rglob("*") if p.is_file() and p.read_bytes()[:2] == b"PK"]
        assert len(files) == 1 and str(b) in str(files[0])
        ws = load_workbook(BytesIO(files[0].read_bytes())).active
        cells = {c.value: c for row in ws.iter_rows() for c in row if isinstance(c.value, str)}
        assert any(v.startswith("Annual return (GSTR-9) worksheet") for v in cells)
        assert any("Check each figure against the portal's auto-filled value" in v for v in cells)
        assert "Not counted: Apr 2026 is not in Kartaa." in cells
        b2b = next(c for v, c in cells.items() if v.startswith("4B "))
        assert [ws.cell(row=b2b.row, column=n).value for n in (2, 4, 5)] == [2000, 180, 180]
        itc = next(c for v, c in cells.items() if v.startswith("6A "))
        assert (ws.cell(row=itc.row, column=2).value, ws.cell(row=itc.row, column=3).value) == (None, 50)
        assert all(c.data_type != "f" for row in ws.iter_rows() for c in row)  # never a formula
    finally:
        set_store(None)
