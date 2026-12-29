"""build_return: the one place that sums a return's supply lines (LLD-5 §5, L5-1).

Reads `filing.v_supply_lines` (view contract v1) for the instance's member sets and hands them to the pure
section builder. Nothing here edits anything. The result carries a fingerprint (SHA-256 over the member lines
and the instance) and the list of what is not built into it yet and must be
entered on the portal by hand, so every screen, check and export shows the same list.

Member sets (LLD-5 §5):
- a monthly GSTR-1 or an IFF: the lines assigned to it;
- a QRMP quarter's GSTR-1: its own lines plus the lines of skipped IFFs forwarded to it and of IFF months never filed
  nor submitted (liability tables), and its own lines plus every IFF month of the quarter for Table 12. An IFF month
  that is filed, or submitted on the portal and not filed yet (#489), keeps its lines in the IFF.
"""

import hashlib
import uuid
from dataclasses import dataclass, replace

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.modules.business.interface import (
    OPERATOR_GSTIN_MARKETPLACES,
    UNIT_SOURCES,
    marketplace_default_unit,
    marketplace_operator_gstin,
)
from app.modules.refdata import uqc_codes

from .gstr1 import Amounts, Gstr1Sections, SupplyLine, build_sections
from .gstr1.sections import PENDING_PLAIN, hsn_total, liability, reconciliation_gap
from .periods import BOUND, ReturnInstance, instances_between, submitted_on

_LINE_COLUMNS = (
    "source_kind, source_id, source_ref, gstin, doc_date, doc_number, doc_kind, supply_class, pos_state_code,"
    " rate, hsn, uqc, quantity, taxable_value, igst, cgst, sgst, cess, doc_value, counterparty_gstin,"
    " counterparty_name, return_instance_id, return_period, original_doc_number, original_doc_date,"
    " operator_gstin, marketplace, note_type"
)

# What every build of uploaded invoices leaves to the seller (#858; team/program-lead/ca-filing-points-settled-v1.md,
# Part 3). Shown with the return, never hidden. Codes are stable; the wording is for people. It names what is not built
# and where it goes on the portal; it never says a CA confirmed anything.
NOT_BUILT = (
    ("exports_sez_rcm", "Exports go in Table 6A, SEZ supplies in 6B, reverse-charge supplies in 4B, exempt and non-GST"
                        " supplies in Table 8 (your nil-rated, 0% supplies are already in the file), and advances in Table 11."),
)
# The accountant's workbook says this about units too. The return's own page doesn't: there check C-18 names every line
# whose unit is missing or not on the list, and stops the file until it is fixed (#933).
M7_OMISSIONS = (
    *((code, f"Not built yet: enter these on the portal yourself. {t}") for code, t in NOT_BUILT),
    ("uqc_mapping", "Units come from your file as typed. Table 12 takes units only from the GST list (OTH for"
                    " others): pick a unit from the GST list for any that is not on it."),
)


MARKETPLACE_LEFT_OUT = ("Flipkart cash back and Meesho price cuts are counted. If you added such a file before Kartaa counted"
                        " them, download the report again and upload the new copy. Table 14"
                        " (supplies through e-commerce operators) is built from your Amazon, Flipkart and Meesho rows,"
                        " one row per operator GSTIN.")


@dataclass(frozen=True)
class CaFlag:
    code: str
    text: str
    kind: str = "portal"  # "portal": not in the return, enter it on the portal; "note": it is in, with something to know


@dataclass(frozen=True)
class ReturnBuild:
    instance: ReturnInstance
    sections: Gstr1Sections
    liability: Amounts
    hsn_total: Amounts
    gap: Amounts  # liability minus Table 12; zero when they agree (L5-7)
    members: tuple[str, ...]  # the documents in it, "doc_number|source_kind|source_id", sorted
    line_items: int
    fingerprint: str
    refdata_as_of: dict[str, str]
    ca_flags: tuple[CaFlag, ...]
    debit_notes: int  # debit notes confirmed before #462, dated in this period, that have no return (so not in it)
    draft: bool  # a return is a draft until it is marked filed and locked
    lines: tuple[SupplyLine, ...] = ()  # every member line (liability and Table 12), for the checks
    # Own live documents cancelled in this return's member sets (#456): out of Tables 4 to 12, counted in Table 13.
    cancelled: tuple["CancelledDoc", ...] = ()
    iff_sections: tuple[Gstr1Sections, ...] = ()  # a quarter's IFF months filed with the IFF; counted in `liability`
    # A quarter's IFF months not marked filed (#483): their lines are in the quarter's tables. (period label, document numbers)
    unfiled_iffs: tuple[tuple[str, tuple[str, ...]], ...] = ()
    # A quarter's IFF months submitted on the portal and not filed (#489): their lines stay with the IFF, which must still
    # be filed, so the quarter cannot be exported yet (check C-20). (period label, document numbers)
    submitted_iffs: tuple[tuple[str, tuple[str, ...]], ...] = ()


@dataclass(frozen=True)
class CancelledDoc:
    doc_kind: str
    doc_number: str


def _cancelled(tx: Session, instance: ReturnInstance, ids: list[uuid.UUID]) -> list[CancelledDoc]:
    rows = tx.execute(
        text(f"select doc_kind, doc_number from sales.v_cancelled_documents where {BOUND} and gstin = :g"
             " and return_instance_id = any(:ids) order by doc_number"),
        {"g": instance.gstin, "ids": ids},
    ).all()
    return [CancelledDoc(r.doc_kind, r.doc_number) for r in rows]


def build_return(tx: Session, instance: ReturnInstance) -> ReturnBuild:
    if instance.form not in ("GSTR1", "IFF"):
        raise ValueError(f"{instance.form} is not built from supply lines")
    quarter = _is_qrmp_quarter(tx, instance)
    own = [instance.id]
    iff_months: list[uuid.UUID] = []
    iff_filed: list[uuid.UUID] = []  # IFF months whose lines were filed with the IFF, not with the quarter
    unfiled: list[uuid.UUID] = []  # forwarded IFF months that were never filed (#483), for check C-19
    submitted: list[uuid.UUID] = []  # IFF months submitted on the portal and not filed (#489), for check C-20
    if quarter:
        forwarded, unfiled, submitted = _forwarded_iffs(tx, instance)
        own += forwarded
        for i in instances_between(tx, instance.gstin, instance.period_start, instance.period_end):
            if i.form == "IFF":
                iff_months.append(i.id)
                if i.id not in forwarded:
                    iff_filed.append(i.id)
    liability_lines = _lines(tx, instance, own)
    hsn_lines = _lines(tx, instance, own + iff_months) if quarter else None
    sections = build_sections(liability_lines, kind=instance.form, hsn_lines=hsn_lines)
    iff_builds = [build_sections(_lines(tx, instance, iff_filed), kind="IFF")] if iff_filed else []
    all_lines = liability_lines if hsn_lines is None else _union(liability_lines, hsn_lines)
    debit_notes = _debit_notes(tx, instance)  # an old debit note has no return, so count by the instance's own dates
    cancelled = _cancelled(tx, instance, own + iff_months if quarter else own)
    return ReturnBuild(
        instance=instance,
        sections=sections,
        liability=liability(sections, *iff_builds),
        hsn_total=hsn_total(sections),
        # An IFF has no Table 12 (IFFQ FAQ 10), so there is nothing to reconcile it with (#482).
        gap=Amounts() if instance.form == "IFF" else reconciliation_gap(sections, iff_builds=iff_builds),
        members=tuple(sorted({f"{ln.doc_number}|{ln.source_kind}|{ln.source_id}" for ln in all_lines})),
        line_items=sections.line_items,
        fingerprint=_fingerprint(instance, all_lines, debit_notes, cancelled, own),
        refdata_as_of={},  # nothing is read from refdata here: classification used its dated thresholds at confirm
        ca_flags=_flags(tx, instance, all_lines, sections, debit_notes),
        debit_notes=debit_notes,
        draft=instance.status != "filed_locked",
        lines=tuple(all_lines),
        iff_sections=tuple(iff_builds),
        cancelled=tuple(cancelled),
        unfiled_iffs=_months(tx, instance, unfiled, liability_lines),
        submitted_iffs=_months(tx, instance, submitted, hsn_lines or []),
    )


# -- Member sets --------------------------------------------------------------------------


def _is_qrmp_quarter(tx: Session, instance: ReturnInstance) -> bool:
    if instance.form != "GSTR1":
        return False
    r = tx.execute(
        text(f"select filer_frequency from filing.return_instances where {BOUND} and id = :id"),
        {"id": instance.id},
    ).one()
    return r.filer_frequency == "qrmp"


def _forwarded_iffs(
    tx: Session, instance: ReturnInstance
) -> tuple[list[uuid.UUID], list[uuid.UUID], list[uuid.UUID]]:
    """The IFF months whose lines are liability of this quarter (LLD-5 §4, §8): a skipped IFF forwarded here, and an
    IFF of the quarter that was never marked filed (status still `open`). An IFF not filed by its due date can't be
    filed any more, so its invoices and notes go in the quarterly GSTR-1 (AC5-7). The daily skip job that would mark it
    skipped is not built yet (#483), and without this rule the quarter left those lines out of every table but Table
    12. A quarterly GSTR-1 is exported only after the quarter ends, by when every IFF of the quarter is past due, so
    the rule needs no date. An open IFF marked submitted on the portal is the exception (#489, the CA's answer to
    OQ-IFF-2): it can still be filed late and must be, so its lines stay with it, counted in the quarter's liability and
    Table 12 like a filed IFF's. Returns (all forwarded, the open ones among them, the submitted ones left out)."""
    rows = tx.execute(
        text(
            "select id, status from filing.return_instances where "
            f"{BOUND} and form = 'IFF' and ((status = 'skipped' and forwarded_to = :to)"
            " or (status = 'open' and gstin = :g and period_start between :s and :e))"
        ),
        {"to": instance.id, "g": instance.gstin, "s": instance.period_start, "e": instance.period_end},
    ).all()
    sub = submitted_on(tx, [r.id for r in rows if r.status == "open"])
    rows = [r for r in rows if r.id not in sub]
    return [r.id for r in rows], [r.id for r in rows if r.status == "open"], sorted(sub)


def _months(
    tx: Session, instance: ReturnInstance, ids: list[uuid.UUID], lines: list[SupplyLine]
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """(period label, document numbers) for each IFF month in `ids` that has lines."""
    out = []
    for i in instances_between(tx, instance.gstin, instance.period_start, instance.period_end):
        if i.id in ids:
            refs = tuple(sorted({ln.doc_number for ln in lines if ln.return_instance_id == i.id}))
            if refs:
                out.append((i.period_start.strftime("%b %Y"), refs))
    return tuple(out)


def _operator_from_summary(tx: Session, market: str) -> str | None:
    """The marketplace's GSTIN from its own GSTR-1 summary (#910), for a seller who hasn't entered one."""
    from app.modules.imports.interface import summary_operator_gstin  # here: imports.interface imports filing at load

    return summary_operator_gstin(tx, market)


def _unit_from_summary(tx: Session, market: str) -> str | None:
    """The unit the marketplace states in its own GSTR-1 workbook (#934). C-18 still checks it is on the portal's list."""
    from app.modules.imports.interface import summary_unit  # here: imports.interface imports filing at load

    return summary_unit(tx, market)


@dataclass(frozen=True)
class ToFill:
    """What a seller can fill in once, for every line that lacks it, to clear checks C-18 and C-21 (#934)."""

    units: tuple[str, ...]  # whose lines have no unit: a marketplace, or "own_invoices"
    operator_gstins: tuple[str, ...]  # marketplaces whose GSTIN isn't known
    unit_hint: str | None  # the one unit already used for the seller's other sales without one; offered, never applied


def to_fill(tx: Session, b: ReturnBuild) -> ToFill:
    units = {ln.marketplace or "own_invoices" for ln in b.lines if ln.uqc == "NA"}
    markets = {ln.marketplace for ln in b.lines if ln.marketplace and not ln.operator_gstin}
    used = set()
    if units:
        for source in UNIT_SOURCES:
            used.add(marketplace_default_unit(tx, source)
                     or (_unit_from_summary(tx, source) if source in OPERATOR_GSTIN_MARKETPLACES else None))
        used &= set(uqc_codes(tx, b.instance.period_end))
    return ToFill(tuple(s for s in UNIT_SOURCES if s in units),
                  tuple(m for m in OPERATOR_GSTIN_MARKETPLACES if m in markets), used.pop() if len(used) == 1 else None)


def _lines(tx: Session, instance: ReturnInstance, ids: list[uuid.UUID]) -> list[SupplyLine]:
    rows = tx.execute(
        text(
            f"select {_LINE_COLUMNS} from filing.v_supply_lines where {BOUND} and gstin = :g"
            " and return_instance_id = any(:ids)"
        ),
        {"g": instance.gstin, "ids": ids},
    ).all()
    lines = [SupplyLine(**r._mapping) for r in rows]
    # Flipkart's and Amazon's reports do not carry the e-commerce operator's GSTIN; the seller enters it once (D-127,
    # #626). It is applied here, not stored on the confirmed document, so entering or correcting it needs no new upload.
    for market in OPERATOR_GSTIN_MARKETPLACES:
        if any(ln.marketplace == market and not ln.operator_gstin for ln in lines):
            entered = marketplace_operator_gstin(tx, market) or _operator_from_summary(tx, market)
            if entered:
                lines = [replace(ln, operator_gstin=entered) if ln.marketplace == market and not ln.operator_gstin
                         else ln for ln in lines]
    # Neither marketplace's file has a unit. A line whose SKU is the code of an active catalog product takes that product's
    # unit (F2b); otherwise the seller's default for that marketplace (D-127, F2) fills it, then the unit the marketplace
    # states in its own GSTR-1 workbook (#934; Amazon's does). All at build time, like the GSTIN above, and a unit the line
    # has already is never replaced.
    if any(ln.marketplace and ln.uqc == "NA" for ln in lines):
        from app.modules.imports.interface import units_for_lines  # here: imports.interface imports filing at load

        units = units_for_lines(tx, sorted({ln.source_id for ln in lines if ln.marketplace and ln.uqc == "NA"}))
        chosen = {m: marketplace_default_unit(tx, m) or _unit_from_summary(tx, m) for m in {ln.marketplace for ln in lines if ln.marketplace}}

        def _unit(ln: SupplyLine) -> str:
            if not (ln.marketplace and ln.uqc == "NA"):
                return ln.uqc
            return units.get((str(ln.source_id), ln.source_ref)) or chosen[ln.marketplace] or ln.uqc

        lines = [replace(ln, uqc=_unit(ln)) for ln in lines]
    # The seller's own invoices read from a PDF that prints no unit come in as 'NA' too (#852); invoices made in Kartaa and
    # the Excel template always have one. The unit the seller chose for their own invoices fills it, the same way.
    if any(not ln.marketplace and ln.uqc == "NA" for ln in lines):
        own = marketplace_default_unit(tx, "own_invoices")
        if own:
            lines = [replace(ln, uqc=own) if not ln.marketplace and ln.uqc == "NA" else ln for ln in lines]
    return lines


def _union(a: list[SupplyLine], b: list[SupplyLine]) -> list[SupplyLine]:
    seen, out = set(), []
    for ln in (*a, *b):
        if (k := _line_key(ln)) not in seen:
            seen.add(k)
            out.append(ln)
    return out


def _debit_notes(tx: Session, instance: ReturnInstance) -> int:
    return tx.execute(
        text(
            f"select count(*) from imports.v_unsummed_documents where {BOUND} and gstin = :g"
            " and doc_kind = 'debit_note' and doc_date between :s and :e"
        ),
        {"g": instance.gstin, "s": instance.period_start, "e": instance.period_end},
    ).scalar_one()


# -- What the build rests on --------------------------------------------------------------


def _flags(
    tx: Session, instance: ReturnInstance, lines: list[SupplyLine], sections: Gstr1Sections, debit_notes: int
) -> tuple[CaFlag, ...]:
    if not lines and not debit_notes:
        return ()  # #673: a return with nothing in it leaves nothing out
    flags = [CaFlag(*PENDING_PLAIN[t]) for t in sections.pending]  # plain words; the team text stays in sections.py
    if debit_notes:
        flags.append(CaFlag("debit_notes_unsummed", f"{debit_notes} debit note(s) uploaded before debit notes were"
                                                    " supported are not in this return yet. A debit note goes in the"
                                                    " return for the month it was issued: add it on the portal (Table 9B, or"
                                                    " netted into Table 7 for a small sale to a consumer)."))
    flags += [CaFlag(code, t) for code, t in NOT_BUILT]
    if any(ln.source_kind == "marketplace_row" for ln in lines):  # Table 14 is built since #860; this is what it leaves out
        flags.append(CaFlag("marketplace_reports", MARKETPLACE_LEFT_OUT, "note"))
    return tuple(flags)


# -- Fingerprint --------------------------------------------------------------------------


def _line_key(ln: SupplyLine) -> tuple:
    return (
        str(ln.source_id), ln.source_ref, ln.hsn, ln.uqc, str(ln.rate), str(ln.quantity), str(ln.taxable_value),
        str(ln.igst), str(ln.cgst), str(ln.sgst), str(ln.cess), str(ln.doc_value), ln.doc_kind, ln.supply_class,
        ln.doc_number, ln.doc_date.isoformat(), ln.pos_state_code, ln.counterparty_gstin or "",
        ln.original_doc_number or "", ln.original_doc_date.isoformat() if ln.original_doc_date else "",
        *(("marketplace_row", ln.operator_gstin or "") if ln.source_kind == "marketplace_row" else ()),
    )  # fmt: skip
    # Only a marketplace line adds its source kind and operator, so the fingerprint of a return of own documents is what it
    # was before marketplace lines existed (a lock, Table 13 confirmation, worksheet or acceptance compares it).


def _fingerprint(instance: ReturnInstance, lines: list[SupplyLine], debit_notes: int,
                 cancelled: list[CancelledDoc] = (), liability_sets: list[uuid.UUID] = ()) -> str:
    h = hashlib.sha256()
    h.update(f"{instance.id}|{instance.form}|{instance.period}|{debit_notes}\n".encode())
    # A quarter's IFF month moving in or out of its liability tables (filed, submitted, cleared) changes the build even
    # when the member lines are the same (they are all in Table 12), so the instances in them are part of it.
    for i in sorted(str(i) for i in liability_sets if i != instance.id):
        h.update(f"liability|{i}\n".encode())
    for k in sorted(_line_key(ln) for ln in lines):
        h.update("|".join(k).encode() + b"\n")
    for c in sorted((c.doc_kind, c.doc_number) for c in cancelled):  # a cancel changes Table 13, so the build too
        h.update(f"cancelled|{c[0]}|{c[1]}\n".encode())
    return h.hexdigest()
