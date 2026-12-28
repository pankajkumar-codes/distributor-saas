"""Table 13 (documents issued) without a database: the series suggested from documents, the checks of a row, and the JSON
(docs/TABLE13_SPEC.md sections 4 and 6, issue #353). The figures are made up; the file layout is the real tool file's."""

import json
from types import SimpleNamespace

import pytest

from app.modules.filing import export_model as em
from app.modules.filing import render_json as rj
from app.modules.filing import snapshots, table13
from app.modules.filing.checks import c08_documents_issued
from app.modules.filing.table13 import DocRow

from .test_render_json_pure import build_of
from .test_gstr1_sections import PART_A as LINES


def docs_of(*numbers, kind="invoice", live=False):
    return [SimpleNamespace(source_kind="own_invoice", doc_kind=kind, doc_number=n, source_ref=n if live else f"f.xlsx row {i}")
            for i, n in enumerate(numbers, 2)]  # fmt: skip


def row(nature, a, b, total, cancelled=0, source="manual", counted=True):
    return DocRow(nature, a, b, total, cancelled, source, counted)


# -- Suggestions -------------------------------------------------------------------------------------------------


def test_a_series_with_a_number_missing_is_cut_into_two_rows_so_no_range_hides_the_gap():  # #891
    nums = [f"INV/26-27/{n:04d}" for n in (1, 2, 3, 4, 5, 6, 8)]
    a, b = table13.suggest(docs_of(*nums))
    assert (a.nature, a.from_no, a.to_no, a.total, a.cancelled, a.net_issue) == (1, "INV/26-27/0001", "INV/26-27/0006", 6, 0, 6)
    assert (b.from_no, b.to_no, b.total) == ("INV/26-27/0008", "INV/26-27/0008", 1)
    assert a.missing == b.missing == 0 and a.source == "uploaded_own" and a.counted


def test_the_november_series_around_a_non_gst_bill_is_split_as_filed():  # 0018 was a non-GST bill, not uploaded
    nums = [f"VE/11/26-27/{n:04d}" for n in (17, *range(19, 32))]
    out = table13.suggest(docs_of(*nums))
    assert [(r.from_no, r.to_no, r.total) for r in out] == [
        ("VE/11/26-27/0017", "VE/11/26-27/0017", 1), ("VE/11/26-27/0019", "VE/11/26-27/0031", 13)]


def market(market, kind, *numbers):
    return [SimpleNamespace(source_kind="marketplace_row", doc_kind=kind, doc_number=n, source_ref=f"m.csv row {i}",
                            marketplace=market) for i, n in enumerate(numbers, 2)]  # fmt: skip


def test_amazon_and_flipkart_series_are_suggested_counted_and_meesho_sub_orders_are_not():  # D-207
    lines = (docs_of("VE/10/26-27/0015") + market("amazon", "invoice", "IN-15", "IN-16", "IN-17", "IN-18", "IN-19")
             + market("amazon", "credit_note", "CN-3")
             + market("flipkart", "invoice", "NUBBNAD270000001", "NUBCIA3270000001")
             + market("flipkart", "credit_note", *[f"MFAFIWF2700000{n}" for n in (22, 23, 24, 25)])
             + market("meesho", "invoice", "337215366966619840_1", "340269507178744513_1"))
    out = table13.suggest(lines)
    assert [(r.nature, r.source, r.from_no, r.to_no, r.total, r.counted) for r in out] == [
        (1, "uploaded_own", "VE/10/26-27/0015", "VE/10/26-27/0015", 1, True),
        (1, "marketplace", "IN-15", "IN-19", 5, True),
        (1, "marketplace", "NUBBNAD270000001", "NUBBNAD270000001", 1, True),
        (1, "marketplace", "NUBCIA3270000001", "NUBCIA3270000001", 1, True),
        (5, "marketplace", "CN-3", "CN-3", 1, True),
        (5, "marketplace", "MFAFIWF270000022", "MFAFIWF270000025", 4, True),
    ]


def test_lines_of_one_document_count_once_and_credit_notes_are_their_own_nature():
    out = table13.suggest(docs_of("A-1", "A-1", "A-2") + docs_of("CN-1", kind="credit_note"))
    assert [(r.nature, r.from_no, r.to_no, r.total) for r in out] == [(1, "A-1", "A-2", 2), (5, "CN-1", "CN-1", 1)]


def test_an_invoice_cancelled_in_the_app_counts_in_total_and_cancelled_not_net_issue():  # #456
    from app.modules.filing.build import CancelledDoc

    nums = [f"INV/26-11/{n:06d}" for n in (1, 3)]
    (r,) = table13.suggest(docs_of(*nums, live=True), [CancelledDoc("invoice", "INV/26-11/000002")])
    assert (r.from_no, r.to_no, r.total, r.cancelled, r.net_issue, r.missing) == (
        "INV/26-11/000001", "INV/26-11/000003", 3, 1, 2, 0)
    assert r.source == "own_live"
    # A return holding only a cancelled invoice still lists its series.
    (only,) = table13.suggest([], [CancelledDoc("invoice", "INV/26-11/000004")])
    assert (only.total, only.cancelled, only.net_issue) == (1, 1, 0)


def test_two_prefixes_and_two_digit_widths_are_separate_series():
    out = table13.suggest(docs_of("A-001", "A-002", "B-001", "A-0003"))
    assert [(r.from_no, r.to_no, r.total) for r in out] == [("A-0003", "A-0003", 1), ("A-001", "A-002", 2), ("B-001", "B-001", 1)]


def test_the_range_runs_by_the_number_in_the_text_not_by_the_text():
    (r,) = table13.suggest(docs_of("INV-0010", "INV-0009", "INV-0011"))
    assert (r.from_no, r.to_no, r.total, r.missing) == ("INV-0009", "INV-0011", 3, 0)


def test_a_series_made_only_of_live_documents_says_so_and_debit_notes_are_their_own_nature():
    out = table13.suggest(docs_of("INV-1", "INV-2", live=True) + docs_of("DN-1", kind="debit_note"))
    assert sorted((r.nature, r.total) for r in out) == [(1, 2), (4, 1)]  # #462: debit notes are nature 4


def test_nothing_to_suggest_for_no_documents():
    assert table13.suggest([]) == []


# -- The checks of a row -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "rows",
    [
        [row(13, "A-1", "A-2", 2)],
        [row(1, "", "A-2", 2)],
        [row(1, "A-1", "A" * 17, 2)],
        [row(1, "A#1", "A#2", 2)],
        [row(1, "A-1", "A-2", 2, 3)],
        [row(1, "A-1", "A-2", -1)],
        [row(1, "A-2", "A-1", 1)],
        [row(1, "A-1", "B-2", 2)],
        [row(1, "A-01", "A-100", 2)],
        [row(1, "A-1", "A-2", 3)],
        [row(1, "A-1", "A-5", 5), row(1, "A-5", "A-9", 5)],
        [row(1, "A-1", "A-5", 5), row(5, "A-3", "A-9", 5)],
    ],
)
def test_a_row_that_breaks_a_check_is_refused_with_a_reason(rows):
    with pytest.raises(table13.RowInvalid) as e:
        table13.validate(rows)
    assert str(e.value)


def test_good_rows_pass_and_a_number_may_follow_in_another_series():
    table13.validate([row(1, "A-1", "A-5", 5, 1), row(1, "A-6", "A-9", 4), row(1, "B-1", "B-1", 1), row(5, "CN/1", "CN/2", 2)])
    table13.validate([row(6, "RV-1", "RV-1", 1)])


def test_a_row_left_out_overlaps_nothing_so_it_can_be_replaced_by_split_rows():
    """#886: the suggested 0017 to 0031 had one number that is not in this return (a non-GST bill); the person left it
    out and added 0017 and 0019 to 0031 instead, which the overlap check refused."""
    from dataclasses import replace

    suggested = replace(row(1, "VE/11/26-27/0017", "VE/11/26-27/0031", 14), source="uploaded_own", counted=False)
    table13.validate([suggested, row(1, "VE/11/26-27/0017", "VE/11/26-27/0017", 1), row(1, "VE/11/26-27/0019", "VE/11/26-27/0031", 13)])
    with pytest.raises(table13.RowInvalid, match="overlap"):
        table13.validate([replace(suggested, counted=True), row(1, "VE/11/26-27/0019", "VE/11/26-27/0031", 13)])


def test_the_slip_c39_to_c39_for_two_credit_notes_is_refused_with_its_own_numbers():  # #904, his November Meesho slip
    with pytest.raises(table13.RowInvalid) as e:
        table13.validate([row(5, "rqxdz27C39", "rqxdz27C39", 2)])
    assert str(e.value) == "Row 1: from rqxdz27C39 to rqxdz27C39 holds 1 number, but the total issued is 2."
    with pytest.raises(table13.RowInvalid) as e:
        table13.validate([row(5, "rqxdz27C40", "rqxdz27C39", 1)])
    assert str(e.value) == "Row 1: the to number rqxdz27C39 is before the from number rqxdz27C40."
    table13.validate([row(5, "rqxdz27C39", "rqxdz27C40", 2)])


def test_warnings_point_out_gaps_short_totals_and_counts_that_differ_from_the_return_but_never_block():  # #904
    notes = docs_of("rqxdz27C39", "rqxdz27C40", kind="credit_note")
    assert table13.warnings([row(5, "rqxdz27C39", "rqxdz27C40", 2)], notes) == []
    w = table13.warnings([row(5, "rqxdz27C39", "rqxdz27C39", 1)], notes)
    assert w == ["This return holds 2 credit notes, cancelled ones included, but the counted rows for credit notes add up to 1. "
                 "Check the from and to numbers and the totals."]  # fmt: skip
    invs = docs_of(*[f"VE/11/26-27/{n:04d}" for n in (17, *range(19, 32))])
    w = table13.warnings([row(1, "VE/11/26-27/0017", "VE/11/26-27/0017", 1), row(1, "VE/11/26-27/0019", "VE/11/26-27/0031", 13)], invs)
    assert w == ["Rows 1 and 2: no row holds VE/11/26-27/0018. That is fine if it was never issued or was not a GST invoice; "
                 "otherwise add it."]  # fmt: skip
    w = table13.warnings([row(6, "RV-01", "RV-05", 3)])
    assert w == ["Row 1: from RV-01 to RV-05 holds 5 numbers, but the total issued is 3. That is fine if the others were "
                 "never issued; otherwise raise the total."]  # fmt: skip
    assert table13.warnings([row(1, "A-1", "A-1", 1, counted=False)], docs_of("A-1")) == [
        "This return holds 1 invoice, cancelled ones included, but the counted rows for invoices add up to 0. Check the from and "
        "to numbers and the totals."]  # fmt: skip


def test_the_two_natures_message_names_the_problem():
    with pytest.raises(table13.RowInvalid, match="two kinds"):
        table13.validate([row(1, "A-1", "A-5", 5), row(5, "A-3", "A-9", 5)])


# -- Working rows ------------------------------------------------------------------------------------------------


def test_earlier_edits_lie_over_the_suggestions_and_manual_rows_stay():
    sug = table13.suggest(docs_of("A-1", "A-2", "A-3"))
    last = SimpleNamespace(rows=(row(1, "A-1", "A-3", 3, 1, "uploaded_own", False), row(6, "RV-1", "RV-2", 2)))
    out = table13.working_rows(sug, last)
    assert [(r.nature, r.total, r.cancelled, r.counted, r.source) for r in out] == [
        (1, 3, 1, False, "uploaded_own"), (6, 2, 0, True, "manual")]  # fmt: skip
    # a suggestion that moved (a number added) starts again rather than keeping a stale edit
    moved = table13.suggest(docs_of("A-1", "A-2", "A-3", "A-4"))
    assert table13.working_rows(moved, last)[0].cancelled == 0


# -- The file ----------------------------------------------------------------------------------------------------

REAL_FILE_SHAPE = (
    '{"flag":"N","doc_det":[{"docs":[{"cancel":0,"num":1,"totnum":5,"from":"AB-001","to":"AB-005","net_issue":5},'
    '{"cancel":1,"num":2,"totnum":4,"from":"AB-006","to":"AB-009","net_issue":3}],"doc_num":1},'
    + ",".join(f'{{"docs":[],"doc_num":{n}}}' for n in (2, 3, 4))
    + ',{"docs":[{"cancel":0,"num":1,"totnum":2,"from":"CN-001","to":"CN-002","net_issue":2}],"doc_num":5},'
    + ",".join(f'{{"docs":[],"doc_num":{n}}}' for n in range(6, 13))
    + "]}"
)
ROWS = (row(1, "AB-001", "AB-005", 5), row(1, "AB-006", "AB-009", 4, 1), row(5, "CN-001", "CN-002", 2))


def render(docs, **kw):
    return rj.render_json(em.export_model(build_of(LINES), docs), **kw)


def test_table_13_is_written_like_the_real_file_between_hsn_and_the_end():
    text = render(ROWS).decode()
    assert f'"doc_issue":{REAL_FILE_SHAPE}' in text
    keys = list(json.loads(text))
    assert keys.index("hsn") < keys.index("doc_issue") == len(keys) - 1  # fil_dt is left out unless asked for
    assert '"chksum"' not in text.split('"doc_issue"')[1]


def test_without_confirmed_rows_no_doc_issue_is_written_and_the_options_apply():
    assert "doc_issue" not in json.loads(render(()))
    placeholder = render(ROWS, options=rj.Options(chksum="placeholder")).decode().split('"doc_issue"')[1]
    assert '"chksum":"0000' in placeholder
    flagless = json.loads(render(ROWS, options=rj.Options(flags=False)))["doc_issue"]
    assert "flag" not in flagless and len(flagless["doc_det"]) == 12


def test_net_issue_is_total_minus_cancelled_on_every_row_and_nothing_is_a_float():
    doc = json.loads(render(ROWS))["doc_issue"]
    rows = [d for slot in doc["doc_det"] for d in slot["docs"]]
    assert all(d["net_issue"] == d["totnum"] - d["cancel"] for d in rows)
    assert all(type(v) is int for d in rows for k, v in d.items() if k not in ("from", "to"))


def test_table_13_rows_count_toward_the_line_limit_and_go_once_in_the_last_file():
    model = em.export_model(build_of(LINES), ROWS)
    base = em.rows_in(em.export_model(build_of(LINES)))
    assert em.rows_in(model) == base + 3
    parts = em.split(model, base)  # one row too few for everything in one file
    assert len(parts) > 1
    assert [p.docs for p in parts].count(ROWS) == 1 and parts[-1].docs == ROWS


def test_a_snapshot_reproduces_the_rows_after_the_summaries():
    out = snapshots.rows_of(build_of(LINES).sections, ROWS)
    docs = [r for r in out if r["section"] == "docs"]
    assert [(r["nature"], r["from_no"], r["to_no"], r["total_count"], r["cancelled_count"]) for r in docs] == [
        (1, "AB-001", "AB-005", 5, 0), (1, "AB-006", "AB-009", 4, 1), (5, "CN-001", "CN-002", 2, 0)]  # fmt: skip
    assert out[-3:] == docs and [r["row_no"] for r in out] == list(range(1, len(out) + 1))


# -- C-08 over a build, with the store replaced ------------------------------------------------------------------


def test_c08_needs_data_in_tables_4_to_10_a_gstr1_and_counted_rows_for_this_build(monkeypatch):
    b = build_of(LINES)
    monkeypatch.setattr(table13, "counted_rows", lambda tx, build: ())
    (f,) = c08_documents_issued(None, b)
    assert f.code == "C-08" and f.level == "block" and not f.needs_ca_check and "Table 13" in f.message
    monkeypatch.setattr(table13, "counted_rows", lambda tx, build: ROWS)
    assert c08_documents_issued(None, b) == []
    monkeypatch.setattr(table13, "counted_rows", lambda tx, build: ())
    assert c08_documents_issued(None, build_of([])) == []  # a nil return needs no Table 13
    assert c08_documents_issued(None, SimpleNamespace(instance=SimpleNamespace(form="IFF"), sections=b.sections)) == []


# -- Meesho's numbers from its invoice list (#903) ------------------------------------------------------------------
# Made-up sub-orders and numbers in the shape of Meesho's files (prefix, five digits; credit notes with a C).


def meesho_numbers(pairs):
    return {("meesho", kind, sub): frozenset([n]) for kind, sub, n in pairs}


SUBS = [f"90000000000000{n:04d}_1" for n in range(10)]
NOV = ([("invoice", s, f"abcde{27115 + i}") for i, s in enumerate(SUBS)]
       + [("credit_note", SUBS[0], "abcde27C39"), ("credit_note", SUBS[4], "abcde27C40")])


def test_meesho_series_come_from_its_invoice_list_with_nothing_typed():
    lines = market("meesho", "invoice", *SUBS) + market("meesho", "credit_note", SUBS[0], SUBS[4])
    out = table13.suggest(lines, (), meesho_numbers(NOV))
    assert [(r.nature, r.source, r.from_no, r.to_no, r.total, r.counted) for r in out] == [
        (1, "marketplace", "abcde27115", "abcde27124", 10, True),
        (5, "marketplace", "abcde27C39", "abcde27C40", 2, True),
    ]


def build_with(lines, start="2026-11-01", end="2026-11-30"):
    from datetime import date
    inst = SimpleNamespace(period_start=date.fromisoformat(start), period_end=date.fromisoformat(end))
    return SimpleNamespace(lines=tuple(lines), fingerprint="f" * 64, instance=inst)


def test_without_the_list_the_screen_asks_for_meeshos_tax_invoice_zip_and_typing_stays():
    lines = market("meesho", "invoice", *SUBS[:2])
    assert table13.suggest(lines, (), {}) == []
    (msg,) = table13.checks(build_with(lines), {}, ())
    assert "TAX_INVOICE zip" in msg and "Add a series" in msg


def test_a_sub_order_with_two_numbers_is_named_and_left_out_never_guessed():
    lines = market("meesho", "invoice", SUBS[0], SUBS[1])
    numbers = {("meesho", "invoice", SUBS[0]): frozenset({"abcde27115"}),
               ("meesho", "invoice", SUBS[1]): frozenset({"abcde27116", "abcde27999"})}
    out = table13.suggest(lines, (), numbers)
    assert [(r.from_no, r.to_no, r.total) for r in out] == [("abcde27115", "abcde27115", 1)]
    (msg,) = table13.checks(build_with(lines), numbers, ())
    assert SUBS[1] in msg and "abcde27116, abcde27999" in msg


def test_a_sale_with_no_number_and_a_listed_invoice_with_no_sale_are_both_named():
    from datetime import date
    lines = market("meesho", "invoice", SUBS[0], SUBS[1])
    numbers = meesho_numbers([("invoice", SUBS[0], "abcde27115"), ("invoice", SUBS[2], "abcde27117")])
    listed = (table13.Listed("meesho", "invoice", SUBS[0], "abcde27115", date(2026, 11, 2)),
              table13.Listed("meesho", "invoice", SUBS[2], "abcde27117", date(2026, 11, 5)),
              table13.Listed("meesho", "invoice", SUBS[3], "abcde27100", date(2026, 10, 30)))  # another month: not named
    a, b = table13.checks(build_with(lines), numbers, listed)
    assert "1 Meesho sale or return has no number" in a and SUBS[1] in a
    assert "abcde27117" in b and "abcde27100" not in b


def test_a_confirmation_stands_for_the_numbers_too_and_a_return_without_meesho_keeps_its_fingerprint():
    lines = market("meesho", "invoice", *SUBS[:2])
    b = build_with(lines)
    assert table13.fingerprint(b, {}) == b.fingerprint
    assert table13.fingerprint(b, meesho_numbers(NOV)) != b.fingerprint
    own = build_with(docs_of("A-1"))
    assert table13.fingerprint(own, meesho_numbers(NOV)) == own.fingerprint



def test_a_meesho_price_cut_takes_its_cm_number_in_its_own_credit_note_series():  # D-211, #907's price-cut lines
    cut = SimpleNamespace(source_kind="marketplace_row", doc_kind="credit_note", doc_number=f"{SUBS[1]} PC 2026-07-17",
                          source_ref="m.csv row 9", marketplace="meesho", note_type="price_cut")
    lines = market("meesho", "credit_note", SUBS[0]) + [cut]
    numbers = {**meesho_numbers([("credit_note", SUBS[0], "abcde27C1")]),
               ("meesho", "credit_discount", SUBS[1]): frozenset({"abcde27CM1"})}
    out = table13.suggest(lines, (), numbers)
    assert [(r.nature, r.from_no, r.to_no, r.total) for r in out] == [(5, "abcde27C1", "abcde27C1", 1),
                                                                       (5, "abcde27CM1", "abcde27CM1", 1)]
    assert table13.checks(build_with(lines, "2026-07-01", "2026-07-31"), numbers, ()) == []


def test_meesho_series_from_its_list_raise_no_warning_even_where_the_serial_grows_a_digit():  # #903 with #904
    subs = SUBS[:4]
    numbers = meesho_numbers([("invoice", subs[0], "abcde278"), ("invoice", subs[1], "abcde279"),
                              ("invoice", subs[2], "abcde2710"), ("invoice", subs[3], "abcde2711"),
                              ("credit_note", subs[1], "abcde27C1")])  # fmt: skip
    lines = market("meesho", "invoice", *subs) + market("meesho", "credit_note", subs[1])
    rows = table13.suggest(lines, (), numbers)
    assert sorted((r.from_no, r.to_no, r.total) for r in rows) == [("abcde2710", "abcde2711", 2), ("abcde278", "abcde279", 2),
                                                                  ("abcde27C1", "abcde27C1", 1)]  # fmt: skip
    table13.validate(rows)
    assert table13.warnings(rows, lines) == []
def test_flipkart_bank_offer_notes_are_listed_under_the_name_printed_on_them():  # D-213
    from types import SimpleNamespace

    def note(kind, note_type, number):
        return SimpleNamespace(doc_kind=kind, doc_number=number, source_kind="marketplace_row", marketplace="flipkart",
                               source_ref="f row 1", note_type=note_type)
    lines = [note("debit_note", "bank_offer_credit_note", "LY1"), note("debit_note", "bank_offer_credit_note", "LY2"),
             note("credit_note", "bank_offer_debit_note", "LZ1")]
    out = table13.suggest(lines)
    assert [(r.nature, r.from_no, r.to_no, r.total) for r in out] == [(4, "LZ1", "LZ1", 1), (5, "LY1", "LY2", 2)]
    assert table13.warnings(out, lines) == []  # counted under the same name, so the counts agree (#926)


def test_a_meesho_return_with_two_credit_notes_counts_both_and_warns_of_no_slip():  # #924
    lines = market("meesho", "invoice", *SUBS[:3]) + market("meesho", "credit_note", SUBS[1])
    numbers = {**meesho_numbers([("invoice", s, f"abcde{27115 + i}") for i, s in enumerate(SUBS[:3])]),
               ("meesho", "credit_note", SUBS[1]): frozenset({"abcde27C21", "abcde27C28"})}
    rows = table13.suggest(lines, (), numbers)
    assert sorted((r.nature, r.from_no, r.to_no, r.total) for r in rows) == [
        (1, "abcde27115", "abcde27117", 3), (5, "abcde27C21", "abcde27C21", 1), (5, "abcde27C28", "abcde27C28", 1)]
    counts = [w for w in table13.warnings(rows, lines, (), numbers) if "add up to" in w]
    assert counts == []
    said = table13.checks(build_with(lines, "2026-08-01", "2026-08-31"), numbers, ())
    assert len(said) == 1 and "abcde27C21, abcde27C28" in said[0] and "all are counted" in said[0]


def test_a_meesho_sale_with_two_invoice_numbers_is_still_left_out():  # #903 rule kept for invoices
    lines = market("meesho", "invoice", SUBS[0])
    numbers = {("meesho", "invoice", SUBS[0]): frozenset({"abcde27115", "abcde27116"})}
    assert table13.suggest(lines, (), numbers) == []
    assert "more than one number" in table13.checks(build_with(lines, "2026-08-01", "2026-08-31"), numbers, ())[0]


def test_one_number_per_line_keeps_the_fingerprint_of_before():  # confirmations made before #924 still stand
    lines = market("meesho", "invoice", SUBS[0])
    numbers = meesho_numbers([("invoice", SUBS[0], "abcde27115")])
    build = build_with(lines, "2026-08-01", "2026-08-31")
    import hashlib
    h = hashlib.sha256(build.fingerprint.encode())
    h.update(f"|invoice:{SUBS[0]}:abcde27115".encode())
    assert table13.fingerprint(build, numbers) == h.hexdigest()


def test_amazon_numbers_on_zero_value_rows_fill_the_series_and_a_sold_number_is_not_doubled():  # #916, D-217
    lines = market("amazon", "invoice", "IN-1", "IN-3", "IN-5")
    numbers = {("amazon", "zero:Cancel", "IN-2"): frozenset({"IN-2"}),
               ("amazon", "zero:FreeReplacement", "IN-4"): frozenset({"IN-4"}),
               ("amazon", "zero:Cancel", "IN-5"): frozenset({"IN-5"})}  # IN-5 is a sale: the zero row adds nothing
    rows = table13.suggest(lines, (), numbers)
    assert [(r.from_no, r.to_no, r.total, r.cancelled) for r in rows] == [("IN-1", "IN-5", 5, 1)]
    assert table13.warnings(rows, lines, (), numbers) == []
    assert table13.suggest(lines, (), {}) != rows  # without them the series is cut at IN-2 and IN-4
