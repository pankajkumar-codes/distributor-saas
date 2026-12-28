"""The Flipkart readers (R1-M4 S2) on synthetic workbooks built from the spec's headers and quirks.
No database: parse and the hold rule only. The upload path is test_flipkart_postgres.py."""

from decimal import Decimal

from app.modules.imports.models import StagedRowStatus
from app.modules.imports.parsing import RowStatus, parse, read_table
from app.modules.imports.readers.flipkart import FlipkartCashbackReader, FlipkartSalesReader

from .fixtures import flipkart as fx

SALES = FlipkartSalesReader()
CASH = FlipkartCashbackReader()


def sheet(content, name):
    return read_table(content, "Sales Report - Jul 2026.xlsx", sheet=name)


def verdicts(content, key="order_item_id"):
    table = sheet(content, "Sales Report")
    return {r.normalized[key]: (r.status, SALES.classify(r)) for r in parse(table, SALES.profile()).rows if r.normalized}


def test_each_sheet_belongs_to_its_reader_by_headers():
    good = fx.good()
    assert SALES.detect(sheet(good, "Sales Report")) and not CASH.detect(sheet(good, "Sales Report"))
    assert CASH.detect(sheet(good, "Cash Back Report")) and not SALES.detect(sheet(good, "Cash Back Report"))
    assert not SALES.detect(sheet(good, "Help")) and not CASH.detect(sheet(good, "Help"))


def test_a_sheet_that_declares_one_row_is_read_to_the_end():
    table = sheet(fx.good(), "Sales Report")
    assert len(table.rows) == 5  # header and four sales rows, whatever the sheet claims


def test_every_row_parses_and_the_text_numbers_are_exact_decimals():
    result = parse(sheet(fx.good(), "Sales Report"), SALES.profile())
    assert all(r.status == RowStatus.valid for r in result.rows)
    first = result.rows[0]
    assert first.normalized["taxable_value"] == Decimal("100.0") and isinstance(first.normalized["taxable_value"], Decimal)
    assert first.normalized["cgst_rate"] == Decimal("9.0")  # percent as written, not scaled
    assert first.raw["Taxable Value (Final Invoice Amount -Taxes)"] == "100.0"


def test_money_stays_signed_and_a_return_is_not_a_duplicate_of_its_sale():
    rows = parse(sheet(fx.good(), "Sales Report"), SALES.profile()).rows
    assert rows[2].normalized["taxable_value"] == Decimal("-100.0")
    assert rows[2].status == RowStatus.valid  # same item id as row 1, different event


def test_the_gstin_is_read_by_header_and_a_second_seller_is_refused():
    assert SALES.gstin(sheet(fx.good(), "Sales Report")) == fx.OWN
    assert CASH.gstin(sheet(fx.good(), "Cash Back Report")) == fx.OWN
    mixed = fx.workbook([fx.sale("1"), fx.sale("2", gstin=fx.OTHER)])
    assert SALES.gstin(sheet(mixed, "Sales Report")) == "MIXED"
    mixed_notes = fx.workbook([], [fx.note("CN-1"), fx.note("CN-2", gstin=fx.OTHER)])
    assert CASH.gstin(sheet(mixed_notes, "Cash Back Report")) == "MIXED"


def test_held_reasons():
    v = verdicts(fx.held())
    assert v["OI-10"][1] == (StagedRowStatus.held, "blank_hsn")
    assert v["OI-11"][1] == (StagedRowStatus.held, "blank_qty")
    assert v["OI-12"][1] == (StagedRowStatus.held, "unknown_state")
    assert v["OI-13"][1] == (StagedRowStatus.held, "unknown_txn_type")
    assert v["OI-14"][1] == (StagedRowStatus.held, "sanity")  # a rate over 100
    assert v["OI-15"][1] == (StagedRowStatus.held, "sanity")  # a cancellation carrying value
    assert v["OI-16"][1] == (StagedRowStatus.held, "sanity")  # IGST and CGST on one row
    assert v["OI-17"][1] is None


def _classified(sales, treatment):
    from app.modules.imports.readers.flipkart import RETURN_CANCELLATION_KEY

    table = sheet(fx.workbook(sales), "Sales Report")
    context = None if treatment is None else {RETURN_CANCELLATION_KEY: treatment}
    rows = parse(table, SALES.profile()).rows
    return {r.normalized["order_item_id"] + "/" + r.normalized["event_subtype"]: (
        SALES.classify(r) if context is None else SALES.classify(r, context)) for r in rows}


PAIR = [
    fx.sale("1", event="Return", sub="Return", taxable="-100.0", invoice="-118.0"),
    fx.sale("1", event="Return", sub="Return Cancellation", taxable="100.0", invoice="118.0"),
]


def test_a_return_cancellation_nets_against_its_return_when_refdata_says_so():  # D-124, CA go-live queue
    got = _classified(PAIR, "net_against_return")
    assert got == {"OI-1/Return": None, "OI-1/Return Cancellation": None}  # both kept as the signed rows the file states
    table = sheet(fx.workbook(PAIR), "Sales Report")
    taxable = [r.normalized["taxable_value"] for r in parse(table, SALES.profile()).rows]
    assert sum(taxable) == Decimal("0.0")  # the pair nets to nothing


def test_a_return_cancellation_is_held_as_before_when_refdata_says_hold_or_no_context_is_given():
    held = (StagedRowStatus.held, "sanity")
    assert _classified(PAIR, "hold")["OI-1/Return Cancellation"] == held
    assert _classified(PAIR, None)["OI-1/Return Cancellation"] == held


def test_netting_is_only_for_a_return_cancellation_and_the_other_checks_still_apply():
    plain = [fx.sale("2", sub="Cancellation", taxable="100.0", invoice="118.0")]  # before shipment: no supply
    assert _classified(plain, "net_against_return")["OI-2/Cancellation"] == (StagedRowStatus.held, "sanity")
    invoiced = [fx.sale("2", event="Return", sub="Cancellation", taxable="-100.0", invoice="-118.0")]  # its own credit note
    assert _classified(invoiced, None)["OI-2/Cancellation"] is None
    no_hsn = [fx.sale("3", event="Return", sub="Return Cancellation", hsn="")]
    assert _classified(no_hsn, "net_against_return")["OI-3/Return Cancellation"] == (StagedRowStatus.held, "blank_hsn")
    zero = [fx.sale("4", event="Return", sub="Return Cancellation", taxable="0.0", invoice="0.0")]
    assert _classified(zero, "net_against_return")["OI-4/Return Cancellation"][0] == StagedRowStatus.skipped_zero


def test_a_zero_value_cancellation_is_shown_and_left_out_not_dropped():
    v = verdicts(fx.good())
    assert v["OI-3"][1] == (StagedRowStatus.skipped_zero, None)


def test_every_cash_back_row_is_held_for_the_ca():
    rows = parse(sheet(fx.good(), "Cash Back Report"), CASH.profile()).rows
    assert len(rows) == 2 and all(r.status == RowStatus.valid for r in rows)
    assert {CASH.classify(r) for r in rows} == {(StagedRowStatus.held, "cashback_adjustment")}


def test_cash_back_rows_that_read_cleanly_are_used_once_they_are_counted_and_the_rest_are_held():  # #906
    back = {**fx.note("DN-1", doc="Debit Note", sub="Return"), "Invoice Amount": "-10.0", "Taxable Value": "-8.47",
            "CGST Amount": "-0.76", "SGST (or UTGST) Amount": "-0.76"}
    notes = [fx.note("CN-1"), back, fx.note("DN-2", doc="Debit Note"), fx.note("X-1", doc="Memo"), fx.note("CN-2", state=""),
             fx.note("CN-3", date=""), fx.note("CN-4", buyer="27AAPFU0939F1ZV")]
    rows = parse(sheet(fx.workbook([], notes), "Cash Back Report"), CASH.profile()).rows
    held = StagedRowStatus.held
    assert [CASH.classify(r, {"imports.cashback_treatment": "count_with_sale"}) for r in rows] == [
        None, None, (held, "sanity"), (held, "unknown_txn_type"), (held, "unknown_state"), (held, "sanity"), (held, "sanity")]


def test_personal_columns_are_not_stored():
    row = parse(sheet(fx.good(), "Sales Report"), SALES.profile()).rows[0]
    assert "Customer Name" not in row.raw and "Customer's Delivery Address" not in row.raw
    assert "Made Up Buyer" not in str(row.normalized) + str(row.raw)


def test_the_real_layout_reads_every_row_with_its_sgst_columns_and_fractional_dates():
    content = fx.real_layout()
    sales = sheet(content, "Sales Report")
    assert SALES.detect(sales) and not CASH.detect(sales) and SALES.gstin(sales) == fx.OWN
    rows = parse(sales, SALES.profile()).rows
    assert [r.status for r in rows] == [RowStatus.valid] * 3
    assert rows[0].normalized["sgst_rate"] == Decimal("9.0") and rows[0].normalized["sgst_tax"] == Decimal("9.0")
    assert rows[0].normalized["buyer_invoice_date"].isoformat() == "2026-07-04T10:00:00"
    assert [SALES.classify(r) for r in rows] == [None, None, None]
    notes = sheet(content, "Cash Back Report")
    assert CASH.detect(notes)
    (note,) = parse(notes, CASH.profile()).rows
    assert note.status == RowStatus.valid and note.normalized["sgst_tax"] == Decimal("0.76")
    assert note.normalized["invoice_date"].isoformat() == "2026-07-10T00:00:00"


def test_both_profiles_are_verified_against_real_reports():
    assert SALES.profile().verified and CASH.profile().verified


def test_a_lower_case_gstin_is_the_same_seller_as_its_upper_case_form():
    content = fx.workbook([fx.sale("1"), fx.sale("2", gstin=fx.OWN.lower())])
    assert SALES.gstin(sheet(content, "Sales Report")) == fx.OWN


def test_a_header_only_sheet_has_no_rows():
    content = fx.workbook([fx.sale("1")], [])
    assert SALES.has_rows(sheet(content, "Sales Report")) and not CASH.has_rows(sheet(content, "Cash Back Report"))


# --- A business buyer and a cess (#908) --------------------------------------------------------------------------------

STATES = {"west bengal": "19", "19": "19", "maharashtra": "27", "27": "27"}


def _real(**cells):
    """One made-up inter-state sale under the real report's headers, with these cells set."""
    import io

    import openpyxl

    row = fx._as_real(fx.sale("1", intra=False, state="Maharashtra"), "Buyer Invoice Date")
    row.update({"Business GST Number": "NA", "Luxury Cess Amount": "0.0", **cells})
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sales Report"
    ws.append(fx.REAL_SALES_HEADERS)
    ws.append([row.get(h, "") for h in fx.REAL_SALES_HEADERS])
    out = io.BytesIO()
    wb.save(out)
    (parsed,) = parse(sheet(out.getvalue(), "Sales Report"), SALES.profile()).rows
    return parsed


def _verdict(row):
    return SALES.classify(row, {"state_codes": STATES})


def test_a_business_buyers_gstin_is_read_and_na_is_a_consumer():
    assert _real().normalized["buyer_gstin"] is None and _verdict(_real()) is None
    b2b = _real(**{"Business GST Number": fx.OTHER})
    assert b2b.normalized["buyer_gstin"] == fx.OTHER and _verdict(b2b) is None


def test_a_buyer_gstin_we_cannot_read_holds_the_row_instead_of_making_it_a_consumer_sale():
    assert _verdict(_real(**{"Business GST Number": "27DEMOB5678B1Z"})) == (StagedRowStatus.held, "sanity")
    assert _verdict(_real(**{"Business GST Number": fx.OTHER[:-1] + "A"})) == (StagedRowStatus.held, "sanity")


def test_a_business_buyer_in_another_state_than_the_delivery_is_held_for_its_place_of_supply():
    row = _real(**{"Business GST Number": fx.OTHER, "Customer's Delivery State": "West Bengal"})
    assert _verdict(row) == (StagedRowStatus.held, "bill_ship_diff")


def test_a_cess_is_held_not_dropped():
    assert _verdict(_real(**{"Luxury Cess Amount": "5.0"})) == (StagedRowStatus.held, "sanity")


def test_the_new_columns_do_not_make_a_file_imported_before_look_changed():
    without = parse(sheet(fx.workbook([fx.sale("1", intra=False, state="Maharashtra")]), "Sales Report"), SALES.profile()).rows[0]
    assert _real().content_hash == without.content_hash
    assert _real(**{"Business GST Number": fx.OTHER}).content_hash != without.content_hash
