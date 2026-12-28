"""Credit and debit notes a supplier issues (#551), against a confirmed purchase bill or without one (#890).

The GST portal nets B2B credit notes out of GSTR-3B Table 4(A)(5) and adds debit notes (3B FAQ Q6; GST CA expert answer,
team/program-lead/ca-purchase-itc-3b-answer-v1.md section 5), so the worksheet's purchase-bills tab reads the notes in the
month of their date. A note follows its bill's section and reverse-charge tick. It never moves stock: a credit note may be
a price cut with nothing returned; goods sent back are adjusted on the Stock page. Notes are insert-only, like bills.

A credit note cannot take more off a bill than is left on it (its lines, plus debit notes, less earlier credit notes),
head by head. Notes on one bill are added one at a time: the bill's file row is locked, as the confirm does.

A note whose bill is not in Kartaa (#890: Amazon's fee credit notes name no invoice; a bill may be from before the business
used Kartaa) carries its own supplier, section and reverse-charge tick, and the original invoice only if the note prints
one. It is put on a bill only when exactly one confirmed bill from that supplier has that number; otherwise it stays on its
own, and nothing is guessed. An uploaded credit-note file is recorded the same way, and its draft is then settled.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.modules.business.interface import fy_of
from platform_common import audit
from platform_common.errors import Conflict, Deny, Invalid
from platform_common.ids import uuid7
from platform_common.uow import UnitOfWork

from app.modules.business.interface import check_gstin, gstin_message

from .purchases import _fold, _purpose, get_draft, get_file

KINDS = ("credit", "debit")
AMOUNTS = ("taxable_value", "igst", "cgst", "sgst", "cess")


@dataclass(frozen=True)
class Note:
    id: uuid.UUID
    review_id: uuid.UUID | None  # None: the note's bill is not in Kartaa (#890)
    kind: str
    note_number: str
    note_date: date
    taxable_value: Decimal
    igst: Decimal
    cgst: Decimal
    sgst: Decimal
    cess: Decimal
    created_at: datetime
    supplier_gstin: str = ""
    supplier_name: str | None = None
    doc_number: str | None = None  # the bill's number, or the original invoice the note names (#890)
    doc_date: date | None = None
    purpose: str | None = None  # the bill's section, or the note's own
    reverse_charge: bool | None = None
    draft_id: uuid.UUID | None = None  # the uploaded file's draft it was recorded from


_COLUMNS = ("n.id, n.review_id, n.kind, n.note_number, n.note_date, n.taxable_value, n.igst, n.cgst, n.sgst, n.cess,"
            " n.created_at, v.supplier_gstin, v.supplier_name, v.doc_number, v.doc_date, v.purpose, v.reverse_charge,"
            " n.draft_id")
_FROM = (" from imports.purchase_notes n join imports.v_purchase_notes v on v.note_id = n.id"
         " and v.business_id = n.business_id")


def _bill(uow: UnitOfWork, review_id: uuid.UUID):
    row = uow.tx.execute(text(
        "select r.supplier_gstin, r.doc_date, d.file_id from imports.purchase_reviews r"
        " join imports.purchase_drafts d on d.id = r.draft_id and d.business_id = r.business_id"
        " where r.id = :r and r.business_id = :b and r.decision = 'confirmed'"),
        {"r": review_id, "b": uow.principal.business_id}).one_or_none()
    if row is None:
        raise Deny("not_found")  # unknown, discarded, or another business's bill
    return row


def list_for(uow: UnitOfWork, review_id: uuid.UUID) -> list[Note]:
    _bill(uow, review_id)
    rows = uow.tx.execute(text(
        f"select {_COLUMNS}{_FROM} where n.business_id = :b and n.review_id = :r"
        " order by n.note_date, n.created_at, n.id"), {"b": uow.principal.business_id, "r": review_id}).all()
    return [Note(*r) for r in rows]


def list_all(uow: UnitOfWork, limit: int, offset: int) -> tuple[list[Note], bool]:
    """Every note the business recorded, on a bill or not (#890), latest first."""
    rows = uow.tx.execute(text(
        f"select {_COLUMNS}{_FROM} where n.business_id = :b order by n.note_date desc, n.created_at desc, n.id desc"
        " limit :n offset :o"), {"b": uow.principal.business_id, "n": limit + 1, "o": offset}).all()
    return [Note(*r) for r in rows[:limit]], len(rows) > limit


def _get(uow: UnitOfWork, note_id: uuid.UUID) -> Note:
    row = uow.tx.execute(text(f"select {_COLUMNS}{_FROM} where n.id = :i and n.business_id = :b"),
                         {"i": note_id, "b": uow.principal.business_id}).one()
    return Note(*row)


def _left(uow: UnitOfWork, review_id: uuid.UUID) -> dict[str, Decimal]:
    """What is left on the bill, head by head: its lines, plus debit notes, less credit notes."""
    b = uow.principal.business_id
    lines = uow.tx.execute(text(
        "select coalesce(sum(taxable_value), 0), coalesce(sum(igst), 0), coalesce(sum(cgst), 0),"
        " coalesce(sum(sgst), 0), coalesce(sum(cess), 0) from imports.purchase_review_lines"
        " where business_id = :b and review_id = :r"), {"b": b, "r": review_id}).one()
    notes = uow.tx.execute(text(
        "select coalesce(sum(case kind when 'debit' then taxable_value else -taxable_value end), 0),"
        " coalesce(sum(case kind when 'debit' then igst else -igst end), 0),"
        " coalesce(sum(case kind when 'debit' then cgst else -cgst end), 0),"
        " coalesce(sum(case kind when 'debit' then sgst else -sgst end), 0),"
        " coalesce(sum(case kind when 'debit' then cess else -cess end), 0)"
        " from imports.purchase_notes where business_id = :b and review_id = :r"), {"b": b, "r": review_id}).one()
    return {name: Decimal(x) + Decimal(y) for name, x, y in zip(AMOUNTS, lines, notes, strict=True)}


def _check(kind: str, note_number: str, note_date: date, amounts: dict[str, Decimal], today: date) -> str:
    if kind not in KINDS:
        raise Invalid("note_kind_invalid", "Say whether it is a credit note or a debit note", field="kind")
    number = (note_number or "").strip()
    if not number or len(number) > 40 or not number.isprintable():
        raise Invalid("note_number_invalid", "Give the note number as printed", field="note_number")
    if note_date > today:
        raise Invalid("note_date_in_future", "The note date can't be in the future", field="note_date")
    for name in AMOUNTS:
        if amounts[name] < 0:
            raise Invalid("amount_invalid", "Amounts can't be negative", field=name)
    if not any(amounts[name] for name in AMOUNTS):
        raise Invalid("note_empty", "Give the note's taxable value or tax", field="taxable_value")
    return number


def _on_bill(uow: UnitOfWork, review_id: uuid.UUID, kind: str, note_date: date, amounts: dict[str, Decimal]) -> str:
    """Locks the bill and checks the note against it; returns the bill's supplier GSTIN."""
    supplier, bill_date, file_id = _bill(uow, review_id)
    get_file(uow, file_id, lock=True)  # one note at a time per bill, so two credit notes can't both pass the check
    if note_date < bill_date:
        raise Invalid("note_date_before_bill", "The note can't be dated before its bill", field="note_date")
    if kind == "credit":
        left = _left(uow, review_id)
        for name in AMOUNTS:
            if amounts[name] > left[name]:
                raise Invalid("credit_note_too_large",
                              f"This is more than is left on the bill ({left[name]})", field=name)
    return supplier


def _insert(uow: UnitOfWork, *, review_id: uuid.UUID | None, kind: str, supplier: str, number: str, note_date: date,
            amounts: dict[str, Decimal], own: dict, draft_id: uuid.UUID | None = None) -> Note:
    note_id = uuid7()
    try:
        with uow.tx.begin_nested():
            uow.tx.execute(text(
                "insert into imports.purchase_notes (id, business_id, review_id, kind, supplier_gstin, note_number,"
                " note_key, fy, note_date, taxable_value, igst, cgst, sgst, cess, created_by, draft_id, purpose,"
                " reverse_charge, supplier_name, original_number, original_date) values (:i, :b, :r, :k, :g, :n, :nk,"
                " :fy, :d, :tv, :ig, :cg, :sg, :ce, :me, :dr, :pu, :rc, :sn, :on, :od)"),
                {"i": note_id, "b": uow.principal.business_id, "r": review_id, "k": kind, "g": supplier, "n": number,
                 "nk": _fold(number), "fy": fy_of(note_date), "d": note_date, "tv": amounts["taxable_value"],
                 "ig": amounts["igst"], "cg": amounts["cgst"], "sg": amounts["sgst"], "ce": amounts["cess"],
                 "me": uow.principal.user_id, "dr": draft_id, "pu": own.get("purpose"), "rc": own.get("reverse_charge"),
                 "sn": own.get("supplier_name"), "on": own.get("original_number"), "od": own.get("original_date")})
    except IntegrityError as exc:
        if "purchase_notes_one_per_draft" in str(exc.orig):
            raise Conflict("purchase_already_reviewed", "This file has already been recorded") from exc
        if "purchase_notes_one_number" not in str(exc.orig):
            raise
        raise Conflict("purchase_note_exists",
                       "You have already added this note from this supplier", field="note_number") from exc
    audit.record(uow, "imports.purchase_note_added", "purchase_note", note_id,
                 data={"note_id": str(note_id), "review_id": None if review_id is None else str(review_id),
                       "kind": kind, **({"draft_id": str(draft_id)} if draft_id else {})})
    return _get(uow, note_id)


def add(uow: UnitOfWork, review_id: uuid.UUID, *, kind: str, note_number: str, note_date: date,
        amounts: dict[str, Decimal], today: date) -> Note:
    """A note on a confirmed bill (#551): it follows the bill's supplier, section and reverse-charge tick."""
    if kind not in KINDS:
        raise Invalid("note_kind_invalid", "Say whether it is a credit note or a debit note", field="kind")
    _bill(uow, review_id)
    number = _check(kind, note_number, note_date, amounts, today)
    supplier = _on_bill(uow, review_id, kind, note_date, amounts)
    return _insert(uow, review_id=review_id, kind=kind, supplier=supplier, number=number, note_date=note_date,
                   amounts=amounts, own={})


def _the_bill(uow: UnitOfWork, supplier: str, original: str) -> uuid.UUID | None:
    """The one confirmed bill from this supplier with this number, if there is exactly one."""
    rows = uow.tx.execute(text(
        "select id from imports.purchase_reviews where business_id = :b and decision = 'confirmed'"
        " and supplier_gstin = :g and doc_key = :k limit 2"),
        {"b": uow.principal.business_id, "g": supplier, "k": _fold(original)}).all()
    return rows[0][0] if len(rows) == 1 else None


def add_without_bill(uow: UnitOfWork, *, kind: str, supplier_gstin: str, supplier_name: str | None, note_number: str,
                     note_date: date, original_number: str | None, original_date: date | None, purpose: str | None,
                     reverse_charge: bool, amounts: dict[str, Decimal], today: date,
                     draft_id: uuid.UUID | None = None) -> Note:
    """A note recorded on its own (#890). If it names an original invoice that is one confirmed bill here, it goes on
    that bill and is checked against it, as a note added from the bill's page would be."""
    number = _check(kind, note_number, note_date, amounts, today)
    found = check_gstin(supplier_gstin or "", own=False)  # the shape and check character, never "registered"
    if not found.ok:
        raise Invalid("supplier_gstin_invalid", gstin_message(found.errors[0], supplier_gstin or ""),
                      field="supplier_gstin")
    supplier = found.normalised
    name = (supplier_name or "").strip() or None
    if name is not None and (len(name) > 120 or not name.isprintable()):
        raise Invalid("supplier_name_invalid", "The supplier's name is too long", field="supplier_name")
    section = _purpose(purpose)
    if section is None:
        raise Invalid("purpose_invalid", "Say which section the note belongs to", field="purpose")
    if not isinstance(reverse_charge, bool):
        raise Invalid("reverse_charge_invalid", "Say whether this note is under reverse charge", field="reverse_charge")
    original = (original_number or "").strip() or None
    if original is not None and (len(original) > 40 or not original.isprintable()):
        raise Invalid("original_number_invalid", "Give the original invoice number as printed", field="original_number")
    if original_date is not None and original_date > note_date:
        raise Invalid("original_date_after_note", "The original invoice can't be dated after the note",
                      field="original_date")
    bill = _the_bill(uow, supplier, original) if original else None
    if bill is not None:
        _on_bill(uow, bill, kind, note_date, amounts)
        return _insert(uow, review_id=bill, kind=kind, supplier=supplier, number=number, note_date=note_date,
                       amounts=amounts, own={}, draft_id=draft_id)
    return _insert(uow, review_id=None, kind=kind, supplier=supplier, number=number, note_date=note_date,
                   amounts=amounts, draft_id=draft_id,
                   own={"purpose": section, "reverse_charge": reverse_charge, "supplier_name": name,
                        "original_number": original, "original_date": original_date})


def from_draft(uow: UnitOfWork, draft_id: uuid.UUID, **note) -> Note:
    """Records an uploaded credit- or debit-note file as a note (#890), which settles its draft: it can no longer be
    confirmed as a bill or discarded."""
    draft = get_draft(uow, draft_id)
    get_file(uow, draft.file_id, lock=True)  # the same lock as confirming or discarding the file's drafts
    if get_draft(uow, draft_id).decision is not None:
        raise Conflict("purchase_already_reviewed", "This invoice has already been confirmed or discarded")
    return add_without_bill(uow, draft_id=draft_id, **note)
