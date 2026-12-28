"""GSTR-1 sections from supply lines (LLD-5 §5, gstr1-examples Part A). Pure: no
database, no refdata. Classification happened at finalize with the dated refdata
thresholds (`gstr1.b2cl_threshold`, LLD-4 §3.3), so the builder routes by the stored
`supply_class` and never re-classifies (LLD-5 §5, E1/E2).

Which lines go in (the member sets of LLD-5 §5: a quarter's liability lines exclude
locked IFF members, its Table 12 includes every IFF month) is the caller's query; this
module gets the two sets and builds the rows.
"""

from collections.abc import Iterable
from decimal import Decimal

from app.modules.business.interface import gstin_state

from .model import (
    Amounts,
    B2BRow,
    B2CLRow,
    B2CSRow,
    CDNRRow,
    CDNURRow,
    EcoRow,
    Gstr1Sections,
    HSNRow,
    NilRow,
    ReturnKind,
    SupplyLine,
)

# (doc_kind, supply_class) -> section. LLD-4 §3.3 sets a credit note's class: CDNR for a
# registered buyer, CDNUR when the original was B2CL, otherwise B2CS (netted into Table 7). A debit note the same.
ROUTE = {
    ("invoice", "B2B"): "b2b",
    ("invoice", "B2CL"): "b2cl",
    ("invoice", "B2CS"): "b2cs",
    ("credit_note", "CDNR"): "cdnr",
    ("credit_note", "CDNUR"): "cdnur",
    ("credit_note", "B2CS"): "b2cs",
    # A debit note follows the same classes (GST CA expert v2 §3, GSTR-1 FAQ 17 and 19): Table 9B note type D, or
    # netted into B2CS, adding to it (#462).
    ("debit_note", "CDNR"): "cdnr",
    ("debit_note", "CDNUR"): "cdnur",
    ("debit_note", "B2CS"): "b2cs",
}
# Table 12's tab follows the class; a note's class already follows its original (A6, HSN3).
HSN_TAB = {"B2B": "b2b", "CDNR": "b2b", "B2CL": "b2c", "B2CS": "b2c", "CDNUR": "b2c"}
# An IFF carries B2B invoices and registered notes only, and no Table 12 or 13 (IFFQ FAQ 10); since January 2024 it also
# has Table 14 for the marketplace B2B invoices it carries (#872).
IFF_SECTIONS = frozenset({"b2b", "cdnr"})

# Open points these rows rely on; the build carries the list so the return page and the period files show it. Empty since
# #858: every item that was here is settled by the rules (team/program-lead/ca-filing-points-settled-v1.md, Part 3):
# - row tax is the invoice's tax, invoice by invoice, to 2 decimals (rule 59(4)(a), GSTR-1 FAQ Q40; rounding to the
#   rupee is for payment only, s.170);
# - Table 12 quantities are rounded to 2 decimals in the export, as the offline tool's own samples have them;
# - own sales are b2cs Type OE without an e-commerce GSTIN, marketplace sales Type E with the operator's (b2cs.csv
#   template, GSTR-1 FAQ Q26);
# - a B2CS row that nets negative stays held by check C-12, which says how to amend it (Table 10).
# Credit notes netted in Table 12 (A6) and the quarter's Table 12 covering its IFF months (Part B) were settled earlier
# (GSTR-1 FAQ Table-12 Q4; D-124).
PENDING: tuple[str, ...] = ()

# What a business owner reads for each item above: (stable code, plain sentence).
_PLAIN: tuple[tuple[str, str], ...] = ()
PENDING_PLAIN = dict(zip(PENDING, _PLAIN, strict=True))


class BadSupplyLine(ValueError):
    """A supply line the builder must not guess about (CLAUDE.md rule 10)."""


def build_sections(
    lines: Iterable[SupplyLine],
    *,
    kind: ReturnKind = "GSTR1",
    hsn_lines: Iterable[SupplyLine] | None = None,
) -> Gstr1Sections:
    """`lines`: the liability member set (Tables 4A, 5, 7, 9B). `hsn_lines`: Table 12's
    member set when it differs (a QRMP quarter: the quarter plus every IFF month);
    `None` uses `lines`. An IFF gets no B2C and no Table 12."""
    if kind == "IFF" and hsn_lines is not None:
        raise BadSupplyLine("an IFF has no Table 12, so it takes no hsn_lines")
    lines = tuple(lines)
    routed: dict[str, list[SupplyLine]] = {s: [] for s in ("b2b", "b2cl", "b2cs", "cdnr", "cdnur")}
    nil: list[SupplyLine] = []
    for ln in lines:
        section = _route(ln)
        # A line at a 0 rate is a nil-rated supply: GSTR-1 Table 8 and GSTR-3B 3.1(c), not Tables 4A to 9B (GSTR-3B FAQ,
        # auto-population of 3.1(c) from Table 8; #860). It stays in Table 12. An IFF has no Table 8 (IFFQ FAQ 10), so
        # there it is routed as before.
        if ln.rate == 0 and kind != "IFF":
            nil.append(ln)
            continue
        if kind == "IFF" and section not in IFF_SECTIONS:
            raise BadSupplyLine(f"{ln.source_ref}: an IFF carries B2B invoices and registered notes only")
        routed[section].append(ln)
    if kind == "IFF":
        hsn_b2b = hsn_b2c = ()
    else:
        summary = lines if hsn_lines is None else tuple(hsn_lines)
        for ln in summary:
            _route(ln)
        hsn_b2b = _hsn(ln for ln in summary if HSN_TAB[ln.supply_class] == "b2b")
        hsn_b2c = _hsn(ln for ln in summary if HSN_TAB[ln.supply_class] == "b2c")
    return Gstr1Sections(
        kind=kind,
        b2b=tuple(_b2b(routed["b2b"])),
        b2cl=tuple(_b2cl(routed["b2cl"])),
        b2cs=_b2cs(routed["b2cs"]),
        cdnr=tuple(_cdnr(routed["cdnr"])),
        cdnur=tuple(_cdnur(routed["cdnur"])),
        hsn_b2b=hsn_b2b,
        hsn_b2c=hsn_b2c,
        pending=PENDING,
        # An IFF has its own Table 14 for the marketplace B2B invoices it carries (GSTN advisory on Tables 14 and 15 in
        # GSTR-1/IFF, from January 2024), so a quarter's Table 14 does not repeat or lose its IFF months (#872).
        eco=_eco(lines),
        nil=_nil(nil),
    )


def liability(*builds: Gstr1Sections) -> Amounts:
    """Tables 4A + 5 + 7, less 9B credit notes and plus 9B debit notes, plus Table 8's nil-rated value, per head
    (gstr1-examples A8), over one or more builds. Table 8 carries no tax; its value is counted so that the total still equals
    Table 12, which keeps the 0% lines (#860). Table 14 repeats rows already counted, so it is not added."""
    total = Amounts()
    for b in builds:
        for row in (*b.b2b, *b.b2cl, *b.b2cs):
            total += row.amounts
        for row in (*b.cdnr, *b.cdnur):
            total += row.signed
        for row in b.nil:
            total += row.amounts
    return total


def hsn_total(build: Gstr1Sections) -> Amounts:
    """Table 12 B2B + B2C per head."""
    total = Amounts()
    for row in (*build.hsn_b2b, *build.hsn_b2c):
        total += row.amounts
    return total


def reconciliation_gap(build: Gstr1Sections, *, iff_builds: Iterable[Gstr1Sections] = ()) -> Amounts:
    """Liability minus Table 12, per head; zero when they agree (L5-7, A8). A QRMP
    quarter's Table 12 also covers its locked IFF months, so pass those IFF builds too
    (LLD-5 erratum [S6-2], D-043; gstr1-examples Part B)."""
    return liability(build, *iff_builds) - hsn_total(build)


# -- internals ---------------------------------------------------------------------------


def _route(ln: SupplyLine) -> str:
    section = ROUTE.get((ln.doc_kind, ln.supply_class))
    # A marketplace's B2B and B2C large invoices and their notes are built like the seller's own, carrying the operator's
    # GSTIN where the table has one (M-2 "fill", #626 A6/A8); its sales to consumers are Table 7 type E (D-127).
    if section is None:
        raise BadSupplyLine(f"{ln.source_ref}: a {ln.doc_kind} can't be {ln.supply_class}")
    if section in ("b2b", "cdnr") and not ln.counterparty_gstin:
        raise BadSupplyLine(f"{ln.source_ref}: {ln.supply_class} needs the buyer's GSTIN")
    return section


def _amounts(ln: SupplyLine) -> Amounts:
    return Amounts(ln.taxable_value, ln.igst, ln.cgst, ln.sgst, ln.cess)


def _signed(ln: SupplyLine) -> Amounts:
    return -_amounts(ln) if ln.doc_kind == "credit_note" else _amounts(ln)


def _per_document_rate(lines: list[SupplyLine]):
    """Group a document's lines by rate, in document then rate order; the header columns
    must agree across a document's lines (they come from one document row)."""
    groups: dict[tuple, list[SupplyLine]] = {}
    for ln in lines:
        groups.setdefault((ln.source_id, ln.rate), []).append(ln)
    for (_, rate), group in sorted(groups.items(), key=lambda kv: (kv[1][0].doc_date, kv[1][0].doc_number, kv[0][1])):
        first = group[0]
        header = _header(first)
        for ln in group[1:]:
            if _header(ln) != header:
                raise BadSupplyLine(f"{first.source_ref}: lines of one document disagree on {header} vs {_header(ln)}")
        total = Amounts()
        for ln in group:
            total += _amounts(ln)
        yield first, rate, total, tuple(sorted({ln.source_ref for ln in group}))


def _header(ln: SupplyLine) -> tuple:
    return (
        ln.doc_number,
        ln.doc_date,
        ln.doc_value,
        ln.pos_state_code,
        ln.counterparty_gstin,
        ln.original_doc_number,
        ln.original_doc_date,
    )


def _b2b(lines):
    for d, rate, amounts, refs in _per_document_rate(lines):
        yield B2BRow(
            d.counterparty_gstin, d.counterparty_name, d.doc_number, d.doc_date, d.doc_value,
            d.pos_state_code, rate, amounts, refs, d.operator_gstin, bool(d.marketplace),
        )  # fmt: skip


def _b2cl(lines):
    for d, rate, amounts, refs in _per_document_rate(lines):
        yield B2CLRow(d.doc_number, d.doc_date, d.doc_value, d.pos_state_code, rate, amounts, refs, d.operator_gstin,
                      bool(d.marketplace))


def _note_type(ln: SupplyLine) -> str:
    return "D" if ln.doc_kind == "debit_note" else "C"


def _cdnr(lines):
    for d, rate, amounts, refs in _per_document_rate(lines):
        yield CDNRRow(
            d.counterparty_gstin, d.counterparty_name, d.doc_number, d.doc_date, d.doc_value,
            d.pos_state_code, rate, amounts, d.original_doc_number, d.original_doc_date, refs, _note_type(d),
        )  # fmt: skip


def _cdnur(lines):
    for d, rate, amounts, refs in _per_document_rate(lines):
        yield CDNURRow(
            d.doc_number, d.doc_date, d.doc_value, d.pos_state_code, rate, amounts,
            d.original_doc_number, d.original_doc_date, refs, _note_type(d),
        )  # fmt: skip


def _b2cs(lines) -> tuple[B2CSRow, ...]:
    """Per PoS x rate, invoices minus B2CS notes. A row that nets to zero in every head is
    dropped; a negative one is kept for check C-12 (E3)."""
    groups: dict[tuple, tuple[Amounts, set]] = {}
    for ln in lines:
        # A marketplace's supplies are kept apart from the seller's own (type E against type OE) and, for type E, per
        # operator; a return nets into the row of its own operator (D-127, M-9).
        key = (ln.pos_state_code, ln.rate, ln.source_kind == "marketplace_row", ln.operator_gstin or "")
        amounts, refs = groups.get(key, (Amounts(), set()))
        groups[key] = (amounts + _signed(ln), refs | {ln.source_ref})
    return tuple(
        B2CSRow(pos, rate, amounts, tuple(sorted(refs)), operator or None, marketplace)
        for (pos, rate, marketplace, operator), (amounts, refs) in sorted(groups.items())
        if not amounts.is_zero()
    )


def _eco(lines) -> tuple[EcoRow, ...]:
    """Table 14(a): per e-commerce operator GSTIN, the net value and tax of the supplies made through it, from the same lines
    as Tables 4A, 5, 7, 8 and 9B (GSTR-1 manual, Table 14: "GSTIN of e-commerce operator, Net values of supplies, Integrated
    tax, Central tax, State/UT tax, Cess"; GSTR-1 FAQ Q6(j)). A marketplace line without the operator's GSTIN is left out:
    check C-21 blocks the return until the seller enters it. A row that nets to zero is dropped."""
    groups: dict[str, tuple[Amounts, set]] = {}
    for ln in lines:
        if ln.source_kind != "marketplace_row" or not ln.operator_gstin:
            continue
        amounts, refs = groups.get(ln.operator_gstin, (Amounts(), set()))
        groups[ln.operator_gstin] = (amounts + _signed(ln), refs | {ln.source_ref})
    return tuple(EcoRow(op, amounts, tuple(sorted(refs))) for op, (amounts, refs) in sorted(groups.items())
                 if not amounts.is_zero())


def _nil(lines) -> tuple[NilRow, ...]:
    """Table 8 from lines at a 0 rate: inter- or intra-state (the place of supply against the seller's state, the first two
    characters of the GSTIN) and to a registered buyer (with a GSTIN) or not. Only the nil-rated column is filled; exempt and
    non-GST supplies are not built. A row that nets to zero is dropped."""
    groups: dict[str, tuple[Decimal, set]] = {}
    for ln in lines:
        inter = "INTR" if ln.pos_state_code != gstin_state(ln.gstin) else "INTRA"
        kind = f"{inter}{'B2B' if ln.counterparty_gstin else 'B2C'}"
        value, refs = groups.get(kind, (Decimal(), set()))
        groups[kind] = (value + _signed(ln).taxable_value, refs | {ln.source_ref})
    order = {t: i for i, t in enumerate(("INTRB2B", "INTRAB2B", "INTRB2C", "INTRAB2C"))}
    ordered = sorted(groups.items(), key=lambda kv: order[kv[0]])
    return tuple(NilRow(t, Amounts(taxable_value=v), tuple(sorted(refs))) for t, (v, refs) in ordered if v != 0)


def _hsn(lines) -> tuple[HSNRow, ...]:
    """Per HSN x UQC x rate, credit notes reducing quantity and value [CA, A6], debit notes adding. A row
    that nets to zero in quantity and every head is dropped."""
    groups: dict[tuple, tuple[Decimal, Amounts, set]] = {}
    for ln in lines:
        key = (ln.hsn, ln.uqc, ln.rate)
        qty, amounts, refs = groups.get(key, (Decimal(), Amounts(), set()))
        sign = -1 if ln.doc_kind == "credit_note" else 1
        groups[key] = (qty + sign * ln.quantity, amounts + _signed(ln), refs | {ln.source_ref})
    return tuple(
        HSNRow(hsn, uqc, rate, qty, amounts, tuple(sorted(refs)))
        for (hsn, uqc, rate), (qty, amounts, refs) in sorted(groups.items())
        if not (qty == 0 and amounts.is_zero())
    )
