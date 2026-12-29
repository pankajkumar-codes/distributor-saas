"""Purchase tax for the GSTR-3B worksheet (D-129, #546): the confirmed purchase bills of a period, totalled for Table 4(A)(5).

Shown for reference only. Nothing here is saved into the worksheet: the screen's "Copy into 4(A)(5)" puts the total into the
typed entries, which the business checks and saves. The rules are the GST CA expert's answer
(team/program-lead/ca-purchase-itc-3b-answer-v1.md):

- 4(A)(5) "All other ITC" takes domestic tax invoices from registered suppliers that are not under reverse charge, for both
  sections (goods to sell, and setup and business use).
- A bill the business ticked as reverse charge is kept out (its tax is paid in 3.1(d) and claimed in 4(A)(3)).
- A bill on which a supplier from another state charged CGST and SGST is kept out: no ITC, the portal shows it in 4(D)(2).
- A bill with no tax on it (a composition supplier's bill of supply, exempt or nil-rated goods) gives no ITC; it is counted
  so the business sees it, with no amount.
- Bills count in the period the goods arrived (`received_on`, #550; s.16(2)(b), for goods in lots the last lot), or of
  their bill date when the business gave no such date. Credit also needs the bill in GSTR-2B, which the warning says.

Every bill confirmed in the app has a supplier GSTIN (the confirm refuses one without), so "registered supplier" holds.
Imports and ISD bills cannot be confirmed as purchase bills today. Money is Decimal throughout, as stored.

Supplier credit and debit notes (#551) count in the month of their own date: a credit note takes its tax off the 4(A)(5)
total and a debit note adds it, as the portal does from GSTR-2B (3B FAQ Q6). A note is kept out for the same reasons as a
bill, judged on its bill's reverse-charge tick and supplier and on its own tax; a note with no tax changes nothing.
The total can fall below zero when credit notes outweigh the month's bills; the screen then copies nothing for that tax.
"""

import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy import text

from app.modules.business.interface import gstin_state

HEADS = ("igst", "cgst", "sgst", "cess")
PURPOSES = ("resale", "business_use", "marketplace_fees")  # D-129, D-226: the Purchase invoices sections
EXCLUDED = ("reverse_charge", "other_state_cgst_sgst", "no_tax")
MAX_REFS = 20  # bill numbers listed per kept-out reason; the count is always whole

# The CA expert's wording (judgement, not statute text), shown beside the copy button and in the Excel file.
GSTR2B_WARNING = (
    "These totals come from the bills you confirmed. The GST portal fills Table 4 from your GSTR-2B, and you can claim only"
    " what is in GSTR-2B for this month (Rule 36(4)), for goods you have received (Section 16(2)(b)). If your total is"
    " higher, a bill may not be in GSTR-2B yet, or you may not have received the goods: claim it in the month it appears."
    " The portal highlights Table 4(A) in red if you raise it above GSTR-2B.")
CREDIT_NOTE_NOTE = ("Credit notes from suppliers reduce this figure and debit notes add to it. Add them to the bill on the"
                    " Purchase invoices page so this total matches GSTR-2B, which already counts them.")
NOTE_KINDS = ("credit", "debit")
BLOCKED_NOTE = (
    "Some purchases never get input tax credit (Section 17(5)), for example: motor vehicles for carrying people (with some"
    " exceptions), food and drinks, outdoor catering, beauty and health services, club or gym membership, travel benefits"
    " for staff, building or civil works on your premises (other than plant and machinery), goods for personal use, and"
    " goods lost, stolen, destroyed, written off or given away as gifts or free samples. If a bill here is one of these,"
    " its tax goes in Table 4(B)(1) as a reversal, not as a claim.")
DEPRECIATION_NOTE = ("Do not claim this tax as input tax credit if you also include it in the asset's cost for income-tax"
                     " depreciation (Section 16(3)).")
EXEMPT_NOTE = "If you also sell exempt goods, part of this credit may need reversing (Rule 43)."
REASON_TEXT = {
    "reverse_charge": "Reverse charge: you pay this tax in 3.1(d) and claim it in 4(A)(3), not here.",
    "other_state_cgst_sgst": ("A supplier from another state charged CGST and SGST: no input tax credit. The portal shows"
                              " it in 4(D)(2). Ask the supplier for a corrected bill with IGST."),
    "no_tax": "No tax on the bill (for example a composition supplier's bill of supply, or exempt goods): no credit.",
}


@dataclass
class Group:
    key: str
    bills: int = 0
    taxes: dict = field(default_factory=lambda: {h: Decimal() for h in HEADS})
    refs: list = field(default_factory=list)  # bill and note numbers, for a kept-out reason or a kind of note
    notes: int = 0  # supplier notes in this group (#551)

    def add(self, doc: dict) -> None:
        if doc.get("kind"):
            self.notes += 1
            # A note without a bill in Kartaa names its supplier instead, or its original invoice if it prints one (#890).
            ref = f"{doc['note_number']} (on {doc['doc_number'] or doc['supplier_gstin']})"
        else:
            self.bills += 1
            ref = doc["doc_number"]
        for h in HEADS:
            self.taxes[h] += doc[h]
        if len(self.refs) < MAX_REFS:
            self.refs.append(ref)


@dataclass(frozen=True)
class PurchaseItc:
    sections: tuple  # Group per purpose, in PURPOSES order: the bills counted for 4(A)(5)
    total: dict  # head -> Decimal: the 4(A)(5) figures to copy
    excluded: tuple  # Group per reason in EXCLUDED order, only reasons with bills or notes
    notes: tuple = ()  # Group per kind in NOTE_KINDS order, only kinds with notes: counted, credit off, debit on


def reason_for(bill: dict, own_state: str) -> str | None:
    """Why a bill is kept out of 4(A)(5), or None when it counts."""
    if bill["reverse_charge"]:
        return "reverse_charge"
    if (bill["cgst"] or bill["sgst"]) and gstin_state(bill["supplier_gstin"]) != own_state:
        return "other_state_cgst_sgst"
    if not any(bill[h] for h in HEADS):
        return "no_tax"
    return None


def totals(bills: list[dict], own_state: str, notes: list[dict] = ()) -> PurchaseItc:
    sections = {p: Group(p) for p in PURPOSES}
    excluded = {r: Group(r) for r in EXCLUDED}
    kinds = {k: Group(k) for k in NOTE_KINDS}
    for bill in bills:
        why = reason_for(bill, own_state)
        (excluded[why] if why else sections[bill["purpose"]]).add(bill)
    for note in notes:
        why = reason_for(note, own_state)
        if why == "no_tax":
            continue  # nothing to take off or add
        (excluded[why] if why else kinds[note["kind"]]).add(note)
    total = {h: sum((g.taxes[h] for g in sections.values()), Decimal()) - kinds["credit"].taxes[h]
             + kinds["debit"].taxes[h] for h in HEADS}
    # D-226: the Marketplace fees section is listed only when it has bills, so a business without any sees two as before.
    shown = tuple(g for p, g in sections.items() if p != "marketplace_fees" or g.bills)
    return PurchaseItc(shown, total, tuple(g for g in excluded.values() if g.bills or g.notes),
                       tuple(g for g in kinds.values() if g.notes))


def bills_in(tx, business: uuid.UUID, start: date, end: date) -> list[dict]:
    """One row per confirmed bill whose goods arrived in the period (or, with no such date, dated in it), with its lines' tax summed. Reads only the published view."""
    rows = tx.execute(text(
        "select review_id, supplier_gstin, doc_number, purpose, reverse_charge,"
        " sum(igst) as igst, sum(cgst) as cgst, sum(sgst) as sgst, sum(cess) as cess"
        " from imports.v_purchase_lines where business_id = :b and coalesce(received_on, doc_date) between :s and :e"
        " group by review_id, supplier_gstin, doc_number, doc_date, received_on, purpose, reverse_charge"
        " order by coalesce(received_on, doc_date), supplier_gstin, doc_number, review_id"), {"b": business, "s": start, "e": end}).all()
    return [dict(r._mapping) for r in rows]


def notes_in(tx, business: uuid.UUID, start: date, end: date) -> list[dict]:
    """Supplier credit and debit notes dated in the period, with their bill's section and reverse-charge tick (#551)."""
    rows = tx.execute(text(
        "select note_id, kind, note_number, doc_number, supplier_gstin, purpose, reverse_charge, igst, cgst, sgst, cess"
        " from imports.v_purchase_notes where business_id = :b and note_date between :s and :e"
        " order by note_date, supplier_gstin, note_number, note_id"), {"b": business, "s": start, "e": end}).all()
    return [dict(r._mapping) for r in rows]


def purchase_itc(tx, business: uuid.UUID, gstin: str, start: date, end: date) -> PurchaseItc:
    return totals(bills_in(tx, business, start, end), gstin_state(gstin), notes_in(tx, business, start, end))
