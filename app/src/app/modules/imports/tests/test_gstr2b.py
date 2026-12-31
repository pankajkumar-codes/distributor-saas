"""GSTR-2B reading and matching (#597), pure: no database. Made-up GSTINs and figures only."""

import json
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.modules.imports import gstr2b
from app.modules.imports.gstr2b import Bill, Refused, match, parse

OWN = "19AAPFU0939F1ZS"
SAMPLE = Path(__file__).parent / "fixtures" / "gstr2b" / "sample-072026.json"
PORTAL_SHAPE = Path(__file__).parent / "fixtures" / "gstr2b" / "portal-shape-102026.json"
S1, S2 = "19DEMOS1111S1Z1", "07DEMOT2222T1Z2"
D = Decimal


def sample() -> dict:
    return json.loads(SAMPLE.read_text())


def read(doc=None, gstin=OWN, most=1000):
    return parse(json.dumps(doc if doc is not None else sample()).encode(), gstin, most)


def bill(number, day, taxable, cgst="0", igst="0", gstin=S1, kind="bill", sgst=None, rc=False):
    d = date.fromisoformat(day)
    return Bill(kind, uuid.uuid4(), uuid.uuid4(), gstin, None, number, gstr2b.fold(number), gstr2b.fy_of(d), d, rc,
                D(taxable), D(igst), D(cgst), D(cgst if sgst is None else sgst), D(0))


def run(records, bills, *, seen=frozenset(), tol="1.00"):
    return match(records, bills, D(tol), period_end=date(2026, 7, 31), seen=set(seen), earliest=date(2025, 4, 1))


def by_number(found):
    return {r.record.doc_number: r for r in found.results}


def test_the_sample_reads_into_records_with_decimal_amounts():
    p = read()
    assert p.period == "2026-07" and p.generated_on == date(2026, 8, 14)
    assert [r.doc_number for r in p.records] == ["SUP-1", "SUP/0042", "SUP-9", "DL-77", "DL-78", "SUP-5", "CN-1"]
    assert [r.position for r in p.records] == list(range(1, 8))
    first = p.records[0]
    assert (first.section, first.doc_type, first.supplier_gstin, first.doc_date, first.fy) == (
        "b2b", "invoice", S1, date(2026, 7, 3), "2026-27")
    assert (first.taxable_value, first.cgst, first.sgst, first.igst) == (D(300), D(27), D(27), D(0))
    assert all(isinstance(getattr(r, h), Decimal) for r in p.records for h in gstr2b.HEADS)
    amended = p.records[5]
    assert (amended.section, amended.original_number) == ("b2ba", "SUP-05")
    note = p.records[6]
    assert (note.section, note.doc_type) == ("cdnr", "credit")
    assert p.records[2].reverse_charge and not p.records[4].itc_available and p.records[4].itc_reason == "P"
    assert p.other_counts == {"impg": 1, "isd": 1}
    assert p.records[0].supplier_period == "2026-07" and p.records[0].supplier_filed_on == date(2026, 8, 11)


def test_a_portal_shaped_file_reads_and_its_totals_equal_its_own_summary():
    """The shape of a real October 2026 download (#609, OQ-2B-1), with made-up GSTINs, names, numbers and figures:
    irn, irngendate, srctyp, imsStatus, suptyp, chksum, itcsumm and cpsumm are present and ignored."""
    doc = json.loads(PORTAL_SHAPE.read_text())
    p = read(doc)
    assert p.period == "2026-10" and p.generated_on == date(2026, 11, 14)
    assert [(r.section, r.doc_type) for r in p.records] == [("b2b", "invoice")] * 4 + [("cdnr", "credit")] * 2
    assert p.other_counts == {}
    assert p.records[0].doc_date == date(2026, 10, 2) and p.records[0].supplier_filed_on == date(2026, 11, 11)
    for section, field_name in (("b2b", "inv"), ("cdnr", "nt")):
        records = [r for r in p.records if r.section == section]
        summary = doc["data"]["cpsumm"][section]
        assert len(records) == sum(s["ttldocs"] for s in summary)
        for head, name in (("taxable_value", "txval"), ("igst", "igst"), ("cgst", "cgst"), ("sgst", "sgst"),
                           ("cess", "cess")):
            assert sum(getattr(r, head) for r in records) == sum(D(str(s[name])) for s in summary)
        assert len(records) == sum(len(s[field_name]) for s in doc["data"]["docdata"][section])


def test_a_file_without_the_data_wrapper_is_read_too():
    assert read(sample()["data"]).period == "2026-07"


@pytest.mark.parametrize("content, code", [
    (b"not json", "not_json"),
    (b"\xff\xfe\x00", "not_json"),
    (b'{"a": NaN}', "not_json"),
    (b"[1, 2]", "not_gstr2b"),
    (b'{"data": {"gstin": "19AAPFU0939F1ZS"}}', "not_gstr2b"),
    (b"[" * 100000 + b"]" * 100000, "not_gstr2b"),  # refused whether or not Python can read that deep
])
def test_what_is_not_a_gstr2b_is_refused(content, code):
    with pytest.raises(Refused) as e:
        parse(content, OWN, 1000)
    assert e.value.code == code


def test_another_gstins_file_is_refused():
    with pytest.raises(Refused, match="other_gstin"):
        read(gstin="27AAPFU0939F1ZS")


@pytest.mark.parametrize("change", [
    lambda d: d["data"].update(rtnprd="132026"),
    lambda d: d["data"]["docdata"]["b2b"][0]["inv"][0].update(dt="2026-07-03"),
    lambda d: d["data"]["docdata"]["b2b"][0]["inv"][0].update(txval="1e5x"),
    lambda d: d["data"]["docdata"]["b2b"][0]["inv"][0].update(txval=True),
    lambda d: d["data"]["docdata"]["b2b"][0]["inv"][0].update(itcavl="maybe"),
    lambda d: d["data"]["docdata"]["b2b"][0]["inv"][0].pop("itcavl"),
    lambda d: d["data"]["docdata"]["b2b"][0]["inv"][0].update(inum=""),
    lambda d: d["data"]["docdata"]["b2b"][0]["inv"][0].update(inum="X" * 41),
    lambda d: d["data"]["docdata"]["b2b"][0].update(ctin="not a gstin"),
    lambda d: d["data"]["docdata"]["cdnr"][0]["nt"][0].update(typ="X"),
    lambda d: d["data"]["docdata"].update(b2b={"not": "a list"}),
])
def test_unknown_shapes_are_refused_not_guessed(change):
    doc = sample()
    change(doc)
    with pytest.raises(Refused, match="not_gstr2b"):
        read(doc)


def test_too_many_records_are_refused_not_cut_short():
    with pytest.raises(Refused, match="too_many_records"):
        read(most=6)
    assert len(read(most=7).records) == 7


def test_the_2a_style_amount_names_are_read_too():
    doc = sample()
    d = doc["data"]["docdata"]["b2b"][0]["inv"][0]
    for new, old in (("iamt", "igst"), ("camt", "cgst"), ("samt", "sgst"), ("csamt", "cess")):
        d[new] = d.pop(old)
    assert read(doc).records[0].cgst == D(27)


def test_the_number_folds_like_a_purchase_bill_and_loosely_for_a_possible_match():
    assert gstr2b.fold(" sup - 1 ") == "SUP-1"
    assert gstr2b.loose("SUP/0042") == gstr2b.loose("SUP-42") == "SUP42"
    assert gstr2b.loose("INV-0") == "INV0"


def test_each_result_and_its_ims_action():
    records = read().records
    bills = [
        bill("sup-1", "2026-07-03", "300", "27"),  # matched (number folded)
        bill("SUP-42", "2026-07-10", "1000", "90"),  # possible match for SUP/0042
        bill("SUP-9", "2026-07-11", "500", "45", rc=True),  # reverse charge, date differs
        bill("DL-77", "2026-07-15", "2000", igst="300", gstin=S2),  # amounts differ, 2B higher
        bill("DL-78", "2026-07-16", "100", "9", gstin=S2),  # ITC not available
        bill("CN-1", "2026-07-20", "100", "9", kind="credit"),  # credit note matched
        bill("OLD-1", "2026-06-02", "50", "4.50"),  # in no GSTR-2B: missing
        bill("AUG-1", "2026-08-02", "50", "4.50"),  # after the period: not listed
    ]
    found = run(records, bills)
    r = by_number(found)
    assert (r["SUP-1"].status, r["SUP-1"].ims) == ("matched", "accept")
    assert (r["SUP/0042"].status, r["SUP/0042"].ims, r["SUP/0042"].bill.number) == ("possible", "check_number", "SUP-42")
    assert (r["SUP-9"].status, r["SUP-9"].ims) == ("date_differs", "no_ims_rcm")
    assert (r["DL-77"].status, r["DL-77"].ims, r["DL-77"].differs) == ("amounts_differ", "pending_higher", ("igst",))
    assert r["DL-77"].at_risk == 0  # the bill's tax is lower: nothing of it is short
    assert (r["DL-78"].status, r["DL-78"].ims, r["DL-78"].at_risk) == ("itc_not_available", "no_ims_itc", D(18))
    assert (r["CN-1"].status, r["CN-1"].ims) == ("matched", "accept_credit")
    assert (r["SUP-5"].status, r["SUP-5"].ims) == ("only_in_2b", "pending_find_bill")
    assert [b.number for b in found.missing] == ["OLD-1"]
    assert found.at_risk == D(18) + D(9)


def test_a_lower_gstr2b_puts_the_shortfall_at_risk():
    (rec,) = [r for r in read().records if r.doc_number == "SUP-1"]
    found = run([rec], [bill("SUP-1", "2026-07-03", "300", "30")])
    (res,) = found.results
    assert (res.status, res.ims, res.differs) == ("amounts_differ", "accept_lower", ("cgst", "sgst"))
    assert res.at_risk == D(6) and found.at_risk == D(6)


def test_within_the_tolerance_is_matched_and_outside_it_is_not():
    (rec,) = [r for r in read().records if r.doc_number == "SUP-1"]
    assert run([rec], [bill("SUP-1", "2026-07-03", "301.00", "27.99")]).results[0].status == "matched"
    assert run([rec], [bill("SUP-1", "2026-07-03", "301.01", "27")]).results[0].status == "amounts_differ"
    assert run([rec], [bill("SUP-1", "2026-07-03", "301.01", "27")], tol="5").results[0].status == "matched"


def test_igst_against_cgst_and_sgst_is_never_matched():
    rec = read().records[0]
    tiny = gstr2b.replace(rec, taxable_value=D(1), cgst=D("0.09"), sgst=D("0.09"))
    (res,) = run([tiny], [bill("SUP-1", "2026-07-03", "1", igst="0.18", cgst="0")]).results
    assert (res.status, res.ims) == ("amounts_differ", "pending_tax_type") and "tax_type" in res.differs


def test_a_credit_note_only_in_gstr2b_asks_the_supplier_and_is_never_at_risk():
    note = [r for r in read().records if r.doc_type == "credit"]
    found = run(note, [])
    assert [(x.status, x.ims, x.at_risk) for x in found.results] == [("only_in_2b", "ask_supplier_credit", 0)]
    assert run([], [bill("CN-9", "2026-07-20", "100", "9", kind="credit")]).at_risk == 0


def test_an_invoice_never_matches_a_credit_note_with_the_same_number():
    (rec,) = [r for r in read().records if r.doc_number == "SUP-1"]
    found = run([rec], [bill("SUP-1", "2026-07-03", "300", "27", kind="credit")])
    assert found.results[0].status == "only_in_2b" and [b.kind for b in found.missing] == ["credit"]


def test_a_bill_seen_in_another_months_gstr2b_is_not_missing():
    old = bill("OLD-1", "2026-06-02", "50", "4.50")
    assert run([], [old], seen={(S1, "2026-27", "OLD-1", "bill")}).missing == []
    assert run([], [old]).missing == [old]
    assert run([], [bill("ANCIENT", "2025-03-31", "50", "4.50")]).missing == []  # before the previous FY


def test_a_possible_match_is_offered_once_and_not_listed_missing():
    recs = [r for r in read().records if r.doc_number == "SUP/0042"]
    twin = gstr2b.replace(recs[0], position=99)
    b = bill("SUP-42", "2026-07-10", "1000", "90")
    found = run([recs[0], twin], [b])
    assert [x.status for x in found.results] == ["possible", "only_in_2b"] and found.missing == []


def test_period_end():
    assert gstr2b.period_end("2026-07") == date(2026, 7, 31)
    assert gstr2b.period_end("2026-12") == date(2026, 12, 31)
    assert gstr2b.period_end("2028-02") == date(2028, 2, 29)


def test_the_demo_sample_reads_for_the_demo_business():
    demo = Path(__file__).resolve().parents[6] / "demo" / "samples" / "gstr2b-sample.json"
    p = parse(demo.read_bytes(), "19DEMOA1234A1Z5", 1000)
    assert p.period == "2026-07" and len(p.records) == 7


def test_an_itc_not_available_record_offers_no_possible_match_so_its_bill_stays_at_risk():
    (rec,) = [r for r in read().records if r.doc_number == "SUP/0042"]
    no_itc = gstr2b.replace(rec, itc_available=False, itc_reason="P")
    b = bill("SUP-42", "2026-07-10", "1000", "90")
    found = run([no_itc], [b])
    assert [(x.status, x.ims, x.bill) for x in found.results] == [("itc_not_available", "no_ims_itc", None)]
    assert found.missing == [b] and found.at_risk == D(180)


def test_a_debit_note_matches_a_recorded_debit_note_or_else_a_bill():
    (rec,) = [r for r in read().records if r.doc_number == "SUP-1"]
    debit = gstr2b.replace(rec, section="cdnr", doc_type="debit")
    as_bill = bill("SUP-1", "2026-07-03", "300", "27")
    found = run([debit], [as_bill])
    assert [(x.status, x.bill) for x in found.results] == [("matched", as_bill)] and found.missing == []
    as_note = bill("SUP-1", "2026-07-03", "300", "27", kind="debit")
    found = run([debit], [as_bill, as_note])
    assert found.results[0].bill == as_note and found.missing == [as_bill]
    assert run([], [as_bill], seen={(S1, "2026-27", "SUP-1", "bill")}).missing == []
