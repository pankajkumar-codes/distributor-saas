"""Checks over a built return (LLD-5 §6, GF-5). Each check is a function `(tx, build) -> list[Finding]` in one
registry. In R1-M7 every finding is report-only: nothing here blocks, changes a value or stops a build, and the level
is what the export (R1-M8) will act on. Messages name the row (its file and row number) and what to look at; they never
carry a GSTIN or an amount beyond the figures the person is asked to compare.

What is not decided here: no tolerance is chosen for a tax difference (any difference is shown), and no rule about
where a note goes. `needs_ca_check` is kept on the API for old screens and is always false since #858: every finding here
rests on a rule or a data fact (team/program-lead/ca-filing-points-settled-v1.md).
"""

import hashlib
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.modules.business.interface import channels, check_gstin, fy_of, gstin_state, hsn_min_digits
from app.modules.business.interface import marketplace_operator_gstin as operator_gstin_entered
from platform_common.money import PAISE

from app.modules.refdata import RefdataMissing, gst_rates, provenance_on, state_name, uqc_codes, value_on

from . import table13
from .build import BOUND, ReturnBuild
from .gstr1 import SupplyLine

if TYPE_CHECKING:
    from app.modules.imports.interface import ReportGap, Summary

# Refdata values a build rests on; C-16 names any still marked provisional.
RELIED_ON = (
    "gstr1.b2cl_threshold",
    "hsn.pattern",
    "hsn.min_digits_up_to_threshold",
    "hsn.min_digits_above_threshold",
    "invoice.number.max_length",
    "invoice.number.charset",
)


@dataclass(frozen=True)
class Finding:
    code: str
    level: str  # block | warn | info: what the export will do; M7 only reports
    message: str
    source_refs: tuple[str, ...]
    subject_fp: str  # changes when the rows it is about change, so an acceptance can tell (R1-M8)
    needs_ca_check: bool = False


def _fp(code: str, *parts: str) -> str:
    return hashlib.sha256("|".join((code, *parts)).encode()).hexdigest()


def _line_fp(code: str, ln: SupplyLine) -> str:
    """What an acceptance is tied to: the document and every figure and code on the line, so a corrected line under the
    same file name and row is a different subject and needs a new acceptance (Lead review of #163)."""
    return _fp(
        code, ln.source_ref, str(ln.source_id), ln.doc_number, str(ln.doc_date), ln.doc_kind, ln.supply_class,
        ln.pos_state_code, ln.gstin, ln.counterparty_gstin or "", str(ln.rate), ln.hsn or "", ln.uqc or "",
        str(ln.quantity), str(ln.taxable_value), str(ln.igst), str(ln.cgst), str(ln.sgst), str(ln.cess),
    )  # fmt: skip


def _per_line(code, level, lines, message) -> list[Finding]:
    return [Finding(code, level, message(ln), (ln.source_ref,), _line_fp(code, ln)) for ln in lines]


def _unit(ln: SupplyLine) -> str:
    return f"{ln.doc_kind.replace('_', ' ')} {ln.doc_number}"


def c01_missing_hsn(tx: Session, b: ReturnBuild) -> list[Finding]:
    bad = [ln for ln in b.lines if not (ln.hsn or "").strip()]
    return _per_line("C-01", "block", bad, lambda ln: f"{_unit(ln)} ({ln.source_ref}): HSN is missing.")


A_YEAR = timedelta(days=365)  # how far back a note with no original may reach for its sale's rate (#871)


def c22_rate_not_a_gst_rate(tx: Session, b: ReturnBuild) -> list[Finding]:
    """#871: a line's rate must be a GST rate in force on the sale's day (refdata gst.allowed_rates), so a typo (17, 1.8) or
    a rate that has ended (28% from 1 Feb 2026) is caught here, not at the portal. A credit or debit note takes the rate of
    the sale it changes: its original's day when known, otherwise its own day or a year before it (a note can follow a
    rate change). 0% lines are nil-rated (Table 8) and not checked here."""
    cache: dict = {}

    def rates(day) -> frozenset:
        if day not in cache:
            cache[day] = frozenset(gst_rates(tx, day))
        return cache[day]

    def ok(ln: SupplyLine) -> bool:
        if ln.rate == 0:
            return True
        if ln.doc_kind == "invoice":
            return ln.rate in rates(ln.doc_date)
        days = [ln.original_doc_date] if ln.original_doc_date else [ln.doc_date, ln.doc_date - A_YEAR]
        return any(ln.rate in rates(d) for d in days)

    bad = [ln for ln in b.lines if not ok(ln)]
    return _per_line("C-22", "block", bad,
                     lambda ln: f"{_unit(ln)} ({ln.source_ref}): {ln.rate.normalize():f}% is not a GST rate on "
                                f"{(ln.original_doc_date or ln.doc_date).strftime('%d-%m-%Y')}. Check the rate on the "
                                "document and correct the file.")


def c23_zero_rate_kind(tx: Session, b: ReturnBuild) -> list[Finding]:
    """#873: every 0% line goes to Table 8's nil-rated column (#865), but a line carries only its rate, so an exempt or a
    non-GST supply at 0% lands there too. One warning per return, naming the 0% HSNs, until a kind per product exists."""
    zero = sorted({(ln.hsn or "?") for ln in b.lines if ln.rate == 0})
    if not zero:
        return []
    refs = tuple(sorted({ln.source_ref for ln in b.lines if ln.rate == 0}))
    return [Finding("C-23", "warn", f"Sales at 0% (HSN {', '.join(zero)}) are reported as nil-rated in Table 8. Kartaa can't"
                    " tell nil-rated from exempt or non-GST supplies: if any of these are exempt or non-GST, move them to"
                    " that column of Table 8 on the portal (non-GST also goes in GSTR-3B 3.1(e)).", refs,
                    _fp("C-23", *zero, *refs))]


PLATFORM_NAMES = {"amazon": "Amazon", "flipkart": "Flipkart", "meesho": "Meesho"}
REPORT_NAMES = {"mtr_b2b": "B2B report (MTR B2B)", "mtr_b2c": "B2C report (MTR B2C)", "orders": "sales report",
                "returns": "returns report (tcs_sales_return)", "cashback": "Cash Back sheet"}
# An IFF carries registered buyers only, so only the reports that can name one matter to it.
IFF_REPORTS = {("amazon", "mtr_b2b"), ("flipkart", "orders")}


def c24_marketplace_reports(tx: Session, b: ReturnBuild) -> list[Finding]:
    """C-24 (#909): a marketplace report this period lacks, or one uploaded but not added. Nothing in the figures shows
    it, so the seller is told and either brings the file or accepts that there was none."""
    from app.modules.imports.interface import platform_report_gaps  # here: imports.interface imports filing at load

    chosen = channels(tx)
    start, end = b.instance.period_start, b.instance.period_end
    months = [start.replace(month=m) for m in range(start.month, end.month + 1)]  # a period stays in one calendar year
    gaps = platform_report_gaps(tx, [p for p in PLATFORM_NAMES if getattr(chosen, p)], months)
    return c24_findings(gaps, iff=b.instance.form == "IFF")


def c24_findings(gaps: "list[ReportGap]", *, iff: bool = False) -> list[Finding]:
    out = []
    for g in gaps:
        reports = tuple(r for r in g.reports if not iff or (g.platform, r) in IFF_REPORTS)
        if (g.reports and not reports) or (iff and g.platform == "meesho"):
            continue
        who, month = PLATFORM_NAMES[g.platform], f"{date.fromisoformat(g.month + '-01'):%B %Y}"
        named = " and ".join(REPORT_NAMES[r] for r in reports)
        if not reports:
            text = (f"No {who} report for {month} is uploaded, so no {who} sales are in this return. Upload it, or accept"
                    f" this if you sold nothing on {who} that month.")
        elif g.not_added:
            text = (f"{who}'s {named} for {month} is uploaded but not added to your returns, so it is not in these"
                    " figures. Open Uploads and add it.")
        else:
            text = (f"{who}'s {named} for {month} is not uploaded. Upload it, or accept this if {who} has none for that"
                    " month.")
        out.append(Finding("C-24", "warn", text, (), _fp("C-24", g.platform, g.month, str(g.not_added), *reports)))
    return out


def c25_marketplace_summary(tx: Session, b: ReturnBuild) -> list[Finding]:
    """C-25 (#910): the sales read from a marketplace's reports against the marketplace's own GSTR-1 summary, over the
    summary's dates, in the return its last day falls in. A difference means a report, a row or a correction is missing on
    one side. The summary is never filed; amended sales it lists are named, because Kartaa doesn't put them in Table 10."""
    from app.modules.imports.interface import marketplace_summaries, period_name  # here: imports.interface imports filing

    i = b.instance
    if i.form == "IFF":
        return []
    out = []
    for s in marketplace_summaries(tx):
        if s.gstin != i.gstin or s.period is None or not i.period_start <= s.period[1] <= i.period_end:
            continue
        ours = marketplace_totals(tx, i.gstin, s.marketplace, *s.period)
        entered = operator_gstin_entered(tx, s.marketplace)
        out += c25_findings(s, ours, value_on(tx, "filing.marketplace_summary_tolerance", i.period_end),
                            period_name(*s.period), entered)
    return out


def marketplace_totals(tx: Session, gstin: str, marketplace: str, start: date, end: date) -> tuple[Decimal, ...]:
    """(taxable, IGST, CGST, SGST) of the confirmed sales of a marketplace dated in these days, notes taken off or added."""
    signed = ", ".join(f"coalesce(sum(case when doc_kind = 'credit_note' then -{c} else {c} end), 0)"
                       for c in ("taxable_value", "igst", "cgst", "sgst"))
    return tuple(tx.execute(
        text(f"select {signed} from filing.v_supply_lines where {BOUND} and gstin = :g and marketplace = :m"
             " and doc_date between :a and :z"), {"g": gstin, "m": marketplace, "a": start, "z": end}).one())


def c25_findings(s: "Summary", ours: tuple[Decimal, ...], tolerance: Decimal, months: str, entered: str | None) -> list[Finding]:
    who, theirs = PLATFORM_NAMES[s.marketplace], (s.taxable_value, s.igst, s.cgst, s.sgst)
    out = []
    names = ("sales before tax", "IGST", "CGST", "SGST")
    off = [f"{name} {t} in the summary, {o} in Kartaa" for name, t, o in zip(names, theirs, ours, strict=True)
           if abs(t - o) > tolerance]
    if off:
        out.append(Finding("C-25", "warn", f"{who}'s own GSTR-1 summary for {months} doesn't match the {who} sales in Kartaa: "
                           f"{'; '.join(off)}. Check that every {who} report for those dates is uploaded and added, and look at"
                           " the rows it held or left out.", (),
                           _fp("C-25", s.marketplace, months, *map(str, theirs), *map(str, ours))))
    if s.amended_rows:
        when = f" ({s.amended_periods})" if s.amended_periods else ""
        rows = "1 corrected sale" if s.amended_rows == 1 else f"{s.amended_rows} corrected sales"
        out.append(Finding("C-25", "warn", f"{who}'s summary for {months} lists {rows} of an earlier month{when}. Kartaa doesn't"
                           " put corrections in Table 10. Check them in the file's 10A and 10B sheets, and enter them on the"
                           " GST portal if they are right.", (),
                           _fp("C-25", "amended", s.marketplace, months, str(s.amended_rows), when)))
    if entered and s.operator_gstin and entered != s.operator_gstin:
        out.append(Finding("C-25", "warn", f"The {who} GSTIN you entered in Settings is not the one in {who}'s own summary for"
                           f" {months}. Table 14 and the {who} rows use yours, so check it.", (),
                           _fp("C-25", "operator", s.marketplace, entered, s.operator_gstin)))
    return out


def c02_customer_gstin(tx: Session, b: ReturnBuild) -> list[Finding]:
    bad = [ln for ln in b.lines if ln.counterparty_gstin and not check_gstin(ln.counterparty_gstin, own=False).ok]
    return _per_line("C-02", "block", bad,
                     lambda ln: f"{_unit(ln)} ({ln.source_ref}): the customer GSTIN is not a valid GSTIN.")


def c03_document_number(tx: Session, b: ReturnBuild) -> list[Finding]:
    on = b.instance.period_end
    longest, charset = int(value_on(tx, "invoice.number.max_length", on)), value_on(tx, "invoice.number.charset", on)
    # A marketplace sale in Table 7 carries no number in the file; the sub order or invoice id is the marketplace's, not the
    # seller's own series, so the own-number rule does not apply to it (D-127). A marketplace note in Table 9B does carry one.
    bad = {ln.source_id: ln for ln in b.lines
           if (len(ln.doc_number) > longest or not charset.match(ln.doc_number))
           and not (ln.source_kind == "marketplace_row" and ln.supply_class == "B2CS")}
    return _per_line("C-03", "block", bad.values(),
                     lambda ln: f"{_unit(ln)} ({ln.source_ref}): the number is longer than {longest} characters or "
                                "uses characters the invoice rule does not allow.")


def c04_duplicate_number(tx: Session, b: ReturnBuild) -> list[Finding]:
    seen: dict[tuple, dict] = defaultdict(dict)
    for ln in b.lines:
        seen[(ln.gstin, ln.doc_kind, fy_of(ln.doc_date), ln.doc_number.strip().upper())][ln.source_id] = ln
    out = []
    for (_, kind, _, number), docs in seen.items():
        if len(docs) > 1:
            refs = tuple(sorted({d.source_ref for d in docs.values()}))
            out.append(Finding("C-04", "block", f"The {kind.replace('_', ' ')} number {number} is used by "
                               f"{len(docs)} documents in one financial year ({', '.join(refs)}).", refs,
                               _fp("C-04", kind, number, *sorted(str(i) for i in docs))))
    return out


def c05_place_of_supply(tx: Session, b: ReturnBuild) -> list[Finding]:
    bad = [ln for ln in b.lines if state_name(tx, ln.pos_state_code, ln.doc_date) is None]
    return _per_line("C-05", "block", bad,
                     lambda ln: f"{_unit(ln)} ({ln.source_ref}): the place of supply is not a known state code.")


def c18_unit_not_listed(tx: Session, b: ReturnBuild) -> list[Finding]:
    """A unit the portal's list does not have would be refused by the portal, and mapping it is a guess, so it blocks the
    export (R1-M8). A blank unit is read as 'NA', which is not in our list of the portal's units either."""
    known = uqc_codes(tx, b.instance.period_end)
    return _per_line("C-18", "block", [ln for ln in b.lines if ln.uqc not in known],
                     lambda ln: f"{_unit(ln)} ({ln.source_ref}): " + (
                         ("there is no unit, and the portal's list needs one. Choose a default unit for the marketplace in"
                          " Settings, Marketplaces you sell on." if ln.marketplace else
                          "there is no unit, and the portal's list needs one. Choose a unit for your own invoices in"
                          " Settings, Marketplaces you sell on.") if ln.uqc == "NA"
                         else "the unit is not on the portal's list."))  # fmt: skip


def c10_hsn_digits(tx: Session, b: ReturnBuild) -> list[Finding]:
    months = {(ln.doc_date.year, ln.doc_date.month): ln.doc_date for ln in b.lines}
    digits = {m: hsn_min_digits(tx, d) for m, d in months.items()}
    short = [ln for ln in b.lines if (ln.hsn or "").strip() and len(ln.hsn) < digits[(ln.doc_date.year, ln.doc_date.month)]]
    return _per_line("C-10", "block", short,
                     lambda ln: f"{_unit(ln)} ({ln.source_ref}): the HSN has fewer than "
                                f"{digits[(ln.doc_date.year, ln.doc_date.month)]} digits.")


_C21_FIX = ("The marketplace's report does not give it. Enter Amazon's or Flipkart's GSTIN for your state in Settings,"
            " Marketplaces you sell on.")


def c21_marketplace_operator(tx: Session, b: ReturnBuild) -> list[Finding]:
    """A marketplace's supplies carry the e-commerce operator's GSTIN (`etin`): Table 7 type E, and a marketplace's B2B
    and B2C large invoices too (M-2 "fill", #626). A Meesho file gives it; Flipkart's and Amazon's do not, so their rows
    are blocked from the file until the seller enters it (D-127, A7). Nothing is guessed."""
    small = [
        Finding("C-21", "block", f"The marketplace sales for place of supply {r.pos_state_code} at {r.rate}% have no "
                f"e-commerce operator GSTIN, which the portal needs for Table 7 type E. {_C21_FIX}", r.source_refs,
                _fp("C-21", r.pos_state_code, str(r.rate), *r.source_refs))
        for r in b.sections.b2cs if r.marketplace and not r.operator_gstin
    ]
    invoices = [
        Finding("C-21", "block", f"The marketplace invoice {r.invoice_number} has no e-commerce operator GSTIN, which the"
                f" portal needs for a sale made through a marketplace. {_C21_FIX}", r.source_refs,
                _fp("C-21", r.invoice_number, str(r.rate), *r.source_refs))
        for r in (*b.sections.b2b, *b.sections.b2cl) if r.marketplace and not r.operator_gstin
    ]
    return small + invoices


def c12_negative_b2cs(tx: Session, b: ReturnBuild) -> list[Finding]:
    if value_on(tx, "gstr1_offline.allow_negative_b2cs", b.instance.period_end):
        return []
    heads = ("taxable_value", "igst", "cgst", "sgst", "cess")
    return [
        Finding("C-12", "block", f"The B2CS row for place of supply {r.pos_state_code} at {r.rate}% is negative after "
                "credit notes. It stays held: GSTR-1 reports sales to consumers net of notes, and a negative row may not be "
                "accepted. Reduce the original month's B2CS row with Table 10 (amendment of B2C Others) instead, or "
                "try the row on the portal.", r.source_refs,
                _fp("C-12", r.pos_state_code, str(r.rate), *r.source_refs))
        for r in b.sections.b2cs if any(getattr(r.amounts, h) < 0 for h in heads)
    ]

_RELIED_ON_PLAIN = {
    "gstr1.b2cl_threshold": "the limit for large sales to consumers",
    "hsn.pattern": "the format of an HSN code",
    "hsn.min_digits_up_to_threshold": "how many HSN digits are required",
    "hsn.min_digits_above_threshold": "how many HSN digits are required",
    "invoice.number.max_length": "the rules for invoice numbers",
    "invoice.number.charset": "the rules for invoice numbers",
}


def c16_provisional_values(tx: Session, b: ReturnBuild) -> list[Finding]:
    if not b.lines:
        return []  # #673: an empty return applies none of these rules
    unconfirmed = []
    for key in RELIED_ON:
        try:
            confirmed, _ = provenance_on(tx, key, b.instance.period_end)
        except RefdataMissing:
            confirmed = False
        if not confirmed:
            unconfirmed.append(key)
    if not unconfirmed:
        return []
    plain = list(dict.fromkeys(_RELIED_ON_PLAIN[k] for k in unconfirmed))
    return [Finding("C-16", "warn", "These rules are still marked provisional in Kartaa: " + ", ".join(plain) + ".", (),
                    _fp("C-16", *unconfirmed))]


# -- Checks added with the offline tool in mind (LLD-5 §6: C-13, C-17) ----------------------------------------


def c13_line_items(tx: Session, b: ReturnBuild) -> list[Finding]:
    """More data rows than one file may hold: the export is split into several files (§7), and the person is told to
    watch the tool's own size message."""
    limit = int(value_on(tx, "gstr1.offline_tool.max_lines", b.instance.period_end))
    if b.line_items <= limit:
        return []
    return [Finding("C-13", "warn", f"This return has {b.line_items} rows and one file holds at most {limit}, so the "
                    "export will be made as several files. Upload them one after the other, and check the tool's message "
                    "about the 5 MB file size limit.", (), _fp("C-13", str(b.line_items), str(limit)))]


def _tool_tax(taxable: Decimal, rate: Decimal, parts: int) -> Decimal:
    """What the offline tool works out for one row and one tax head: taxable value x rate, then to the paisa, half up."""
    return (taxable * rate / Decimal(100) / Decimal(parts)).quantize(PAISE, rounding=ROUND_HALF_UP)


def c17_tool_recompute(tx: Session, b: ReturnBuild) -> list[Finding]:
    """C-17 with the paisa tolerance from refdata (`filing.tax_diff_tolerance`, CA go-live queue, D-124)."""
    return c17_findings(b, Decimal(value_on(tx, "filing.tax_diff_tolerance", b.instance.period_end)))


def c17_findings(b: ReturnBuild, tolerance: Decimal) -> list[Finding]:
    """The tool works tax out again for every invoice-and-rate row (taxable value x rate), where we keep the sum of the
    tax of the row's lines. They can differ by a paisa. GSTR-3B is filled from GSTR-1, so the person is shown both figures
    and our figures stay as the invoices have them. Every difference shows and nothing blocks. A row adds up lines that were
    each rounded to the paisa, so a head within `tolerance` (a paisa) for each of its lines is rounding: an info finding,
    with nothing to accept (D-220), because the file carries the invoices' tax as it is. A line that is really off is A-01's,
    line by line, so nothing is hidden by the sum. A larger difference is a warning that says to check the invoice. The law
    has no paisa tolerance (s.170 rounds tax payable only). Cess is not compared (the rule says nothing about it). The invoice's
    figure is what the return carries (CA-2, answered as a judgement in D-124)."""
    s = b.sections
    out = []
    for table, rows in (("Table 4A (B2B)", s.b2b), ("Table 5 (B2CL)", s.b2cl), ("Table 7 (B2CS)", s.b2cs),
                        ("Table 9B (registered notes)", s.cdnr), ("Table 9B (unregistered notes)", s.cdnur)):  # fmt: skip
        for r in rows:
            a = r.amounts
            if a.cgst == 0 and a.sgst == 0:
                pairs = (("IGST", a.igst, _tool_tax(a.taxable_value, r.rate, 1)),)
            else:
                half = _tool_tax(a.taxable_value, r.rate, 2)
                pairs = (("CGST", a.cgst, half), ("SGST", a.sgst, half))
            off = [(head, ours, tool) for head, ours, tool in pairs if ours != tool]
            if not off:
                continue
            figures = "; ".join(f"{head}: your invoice has {ours}, the tool will work out {tool}" for head, ours, tool in off)
            lines = max(1, len(set(r.source_refs)))
            ref = ", ".join(r.source_refs) if lines == 1 else f"{lines} lines added up"
            soft = all(abs(ours - tool) <= tolerance * lines for _, ours, tool in off)
            if soft:
                advice = ("This is rounding: the tax on each line is rounded to the paisa. The file has the tax on your "
                          "invoices.")
            else:
                advice = ("The tool works tax out again for each row, so edit this row's tax in the tool to match your "
                          "invoice. The difference is more than rounding, so check the invoice too.")
            out.append(Finding("C-17", "info" if soft else "warn", f"{table}, {ref} at {r.rate}%: {figures}. {advice}", r.source_refs,
                               _fp("C-17", table, str(r.rate), str(a.taxable_value), str(a.igst), str(a.cgst), str(a.sgst),
                                   *r.source_refs)))
    return out


# -- Invariants and the IFF cap (LLD-5 §6: C-07, C-09, C-11) ------------------------------------------------


def c07_b2b_without_hsn_summary(tx: Session, b: ReturnBuild) -> list[Finding]:
    """One builder makes both, so this should never fire; it is kept as the invariant the BRD list asks for. An IFF
    carries no HSN summary at all (IFFQ FAQ 10), so it is not checked (#482)."""
    if b.instance.form == "IFF" or not b.sections.b2b or b.sections.hsn_b2b:
        return []
    return [Finding("C-07", "block", "Something is wrong on our side: this return has business-to-business invoices but "
                    "no HSN summary for them. Do not use this return. We have been told.", (),
                    _fp("C-07", b.instance.id.hex, b.fingerprint))]


def c09_reconciliation(tx: Session, b: ReturnBuild) -> list[Finding]:
    """The liability tables and the HSN summary must agree on every head (L5-7; a QRMP quarter adds its IFF builds, S6-2,
    which `build.gap` already does). A difference is our error, never the person's, so the words are the system-error ones
    the export gate uses."""
    if b.gap.is_zero():
        return []
    return [Finding("C-09", "block", "Something is wrong on our side: the sections and the HSN summary do not add up. "
                    "Do not use this return. We have been told.", (), _fp("C-09", b.instance.id.hex, b.fingerprint))]


def c19_unfiled_iff(tx: Session, b: ReturnBuild) -> list[Finding]:
    """A quarter carries the lines of an IFF month that was never marked filed (#483). That is right when the IFF was not
    filed on the portal; if it was, they would be reported twice, so the owner is asked to mark it filed first."""
    return [Finding("C-19", "warn", f"The IFF for {label} is not marked filed, so its {len(refs)} business-to-business"
                    " document(s) are included in this quarterly return. If you filed that IFF on the GST portal, mark it"
                    " filed here first so they are not reported twice.", refs, _fp("C-19", b.instance.id.hex, label, *refs))
            for label, refs in b.unfiled_iffs]


def c20_submitted_iff(tx: Session, b: ReturnBuild) -> list[Finding]:
    """A quarter's IFF month was submitted on the portal and not filed (#489). The IFF can still be filed and must be, so
    its documents stay with it and the portal will not take the quarterly GSTR-1 until it is filed (the CA's answer to
    OQ-IFF-2). A block: marking the IFF filed here clears it."""
    return [Finding("C-20", "block", f"The IFF for {label} was submitted on the GST portal but is not marked filed. File it"
                    f" on the portal, then mark it filed here, before you make this quarterly return. Its {len(refs)}"
                    " business-to-business document(s) stay in that IFF, not in this return.", refs,
                    _fp("C-20", b.instance.id.hex, label, *refs))
            for label, refs in b.submitted_iffs]


def c11_iff_cap(tx: Session, b: ReturnBuild) -> list[Finding]:
    """An IFF month may carry B2B supplies up to a limit (CGST Rule 59(2)); the portal refuses an IFF whose B2B and CDNR
    tables together go over it (IFF manual 4.1, 4.2). Assignment already keeps the invoices within it (L5-3), so this is
    the second guard. The sum is the B2B invoices plus the debit notes to registered buyers, gross: whether a credit note
    reduces the total is not stated, so it is left out and the warning comes no later than the portal's (the GST CA's
    answer to OQ-IFF-2, #507)."""
    if b.instance.form != "IFF":
        return []
    cap = Decimal(value_on(tx, "iff.max_taxable_value", b.instance.period_end))
    debit = [r for r in b.sections.cdnr if r.note_type == "D"]
    invoices = sum((r.amounts.taxable_value for r in b.sections.b2b), Decimal())
    notes = sum((abs(r.amounts.taxable_value) for r in debit), Decimal())
    taxable = invoices + notes
    if taxable <= cap:
        return []
    refs = tuple(sorted({ref for r in (*b.sections.b2b, *debit) for ref in r.source_refs}))
    what = "business-to-business invoices" + (f" and debit notes ({notes} of it)" if notes else "")
    return [Finding("C-11", "warn", f"The {what} in this IFF come to {taxable} and the limit for one IFF month is {cap}. "
                    "The GST portal will refuse this IFF. Move some invoices to the quarterly return.", refs,
                    _fp("C-11", str(taxable), str(cap), *refs))]


def c08_documents_issued(tx: Session, b: ReturnBuild) -> list[Finding]:
    """The portal will not generate the summary while Tables 4 to 10, 14 or 15 hold data and Table 13 is empty (spec section 4.5).
    A gate, not a CA question: it fires for a monthly or quarterly GSTR-1 with data and no counted rows confirmed for this build
    as it is now (never confirmed, nothing counted, or stale because a document in the period changed)."""
    if b.instance.form != "GSTR1" or not table13.has_data(b) or table13.counted_rows(tx, b):
        return []
    return [Finding("C-08", "block", "The GST portal will not let you generate the summary until Table 13 (documents issued) is "
                    "filled. Check the suggested rows and confirm them.", (), _fp("C-08", b.instance.id.hex, b.fingerprint))]


# -- Own-invoice and arithmetic findings (decision 6: report-only; a paisa tolerance changes A-01's wording since D-124) --


def _paise(amount: Decimal) -> Decimal:
    return amount.quantize(PAISE, rounding=ROUND_HALF_UP)


def a1_tax_arithmetic(tx: Session, b: ReturnBuild) -> list[Finding]:
    """A-01 with the paisa tolerance from refdata (`filing.tax_diff_tolerance`, D-124, issue #529)."""
    return a1_findings(b, Decimal(value_on(tx, "filing.tax_diff_tolerance", b.instance.period_end)))


def a1_findings(b: ReturnBuild, tolerance: Decimal) -> list[Finding]:
    """The tax on a line against taxable value x rate. Every difference is reported and nothing blocks. A difference
    of `tolerance` (a paisa) or less per line is an info finding, because a product-issued invoice that rounds each
    tax head to the paisa (CGST and SGST each half of the rate, 499.00 at 5% gives 12.48 and 12.48 against 12.475)
    lands there, and it needs no acceptance to export; a larger one stays a warning to check the invoice (D-124, #529)."""
    out = []
    for ln in b.lines:
        expected, tax = ln.taxable_value * ln.rate / Decimal(100), ln.igst + ln.cgst + ln.sgst
        if expected != tax:
            soft = abs(tax - expected) <= tolerance
            if soft:
                says = (f"tax is {tax} but taxable value x rate gives {expected} (difference {tax - expected}). This is a "
                        "paisa from rounding each tax head, so the invoice's figure stands.")
            else:
                says = (f"tax is {tax} but {ln.rate}% of {ln.taxable_value} is {_paise(expected)} (difference "
                        f"{_paise(tax - expected)}). Check the invoice. If it prints the taxable value in two places, see "
                        "that they agree.")
            out += _per_line("A-01", "info" if soft else "warn", [ln],
                             lambda ln: f"{_unit(ln)} ({ln.source_ref}): {says}")
    return out


def a2_heads_vs_place_of_supply(tx: Session, b: ReturnBuild) -> list[Finding]:
    out = []
    for ln in b.lines:
        intra = ln.pos_state_code == gstin_state(ln.gstin)
        if (intra and ln.igst) or (not intra and (ln.cgst or ln.sgst)):
            out += _per_line("A-02", "warn", [ln],
                             lambda ln: f"{_unit(ln)} ({ln.source_ref}): the tax heads do not fit the place of "
                                        "supply (IGST for a supply within the seller's state, or CGST/SGST outside it).")
    return out


def a3_cgst_sgst_differ(tx: Session, b: ReturnBuild) -> list[Finding]:
    bad = [ln for ln in b.lines if ln.cgst != ln.sgst]
    return _per_line("A-03", "warn", bad,
                     lambda ln: f"{_unit(ln)} ({ln.source_ref}): CGST is {ln.cgst} but SGST is {ln.sgst}.")


def a4_number_in_two_years(tx: Session, b: ReturnBuild) -> list[Finding]:
    years: dict[tuple, dict[str, SupplyLine]] = defaultdict(dict)
    for ln in b.lines:
        years[(ln.gstin, ln.doc_kind, ln.doc_number.strip().upper())][fy_of(ln.doc_date)] = ln
    out = []
    for (_, kind, number), by_fy in years.items():
        if len(by_fy) > 1:
            refs = tuple(sorted(ln.source_ref for ln in by_fy.values()))
            out.append(Finding("A-04", "info", f"The {kind.replace('_', ' ')} number {number} is used in more than "
                               f"one financial year ({', '.join(sorted(by_fy))}). Numbers restart each year, so this "
                               "is fine if the years differ.", refs, _fp("A-04", kind, number, *sorted(by_fy))))
    return out


CHECKS: tuple[Callable[[Session, ReturnBuild], list[Finding]], ...] = (
    c01_missing_hsn, c02_customer_gstin, c03_document_number, c04_duplicate_number, c05_place_of_supply,
    c07_b2b_without_hsn_summary, c08_documents_issued, c09_reconciliation, c10_hsn_digits, c11_iff_cap, c12_negative_b2cs, c13_line_items, c21_marketplace_operator, c22_rate_not_a_gst_rate, c23_zero_rate_kind, c24_marketplace_reports, c25_marketplace_summary,
    c16_provisional_values, c17_tool_recompute, c18_unit_not_listed, c19_unfiled_iff, c20_submitted_iff,
    a1_tax_arithmetic, a2_heads_vs_place_of_supply, a3_cgst_sgst_differ, a4_number_in_two_years,
)  # fmt: skip


def run_checks(tx: Session, build: ReturnBuild) -> list[Finding]:
    """Every finding for this build, in registry order and then in row order. Read-only."""
    return [f for check in CHECKS for f in check(tx, build)]
