"""Credit and debit notes a supplier issues against a confirmed purchase bill (#551).

The GST portal nets B2B credit notes out of GSTR-3B Table 4(A)(5) and adds debit notes (3B FAQ Q6; GST CA expert answer,
team/program-lead/ca-purchase-itc-3b-answer-v1.md section 5), so the worksheet's purchase-bills tab reads the notes in the
month of their date. A note follows its bill's section and reverse-charge tick. It never moves stock: a credit note may be
a price cut with nothing returned; goods sent back are adjusted on the Stock page. Notes are insert-only, like bills.

A credit note cannot take more off a bill than is left on it (its lines, plus debit notes, less earlier credit notes),
head by head. Notes on one bill are added one at a time: the bill's file row is locked, as the confirm does.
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

from .purchases import _fold, get_file

KINDS = ("credit", "debit")
AMOUNTS = ("taxable_value", "igst", "cgst", "sgst", "cess")


@dataclass(frozen=True)
class Note:
    id: uuid.UUID
    review_id: uuid.UUID
    kind: str
    note_number: str
    note_date: date
    taxable_value: Decimal
    igst: Decimal
    cgst: Decimal
    sgst: Decimal
    cess: Decimal
    created_at: datetime


_COLUMNS = "id, review_id, kind, note_number, note_date, taxable_value, igst, cgst, sgst, cess, created_at"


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
        f"select {_COLUMNS} from imports.purchase_notes where business_id = :b and review_id = :r"
        " order by note_date, created_at, id"), {"b": uow.principal.business_id, "r": review_id}).all()
    return [Note(*r) for r in rows]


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


def add(uow: UnitOfWork, review_id: uuid.UUID, *, kind: str, note_number: str, note_date: date,
        amounts: dict[str, Decimal], today: date) -> Note:
    if kind not in KINDS:
        raise Invalid("note_kind_invalid", "Say whether it is a credit note or a debit note", field="kind")
    supplier, bill_date, file_id = _bill(uow, review_id)
    get_file(uow, file_id, lock=True)  # one note at a time per bill, so two credit notes can't both pass the check
    number = (note_number or "").strip()
    if not number or len(number) > 40 or not number.isprintable():
        raise Invalid("note_number_invalid", "Give the note number as printed", field="note_number")
    if note_date < bill_date:
        raise Invalid("note_date_before_bill", "The note can't be dated before its bill", field="note_date")
    if note_date > today:
        raise Invalid("note_date_in_future", "The note date can't be in the future", field="note_date")
    for name in AMOUNTS:
        if amounts[name] < 0:
            raise Invalid("amount_invalid", "Amounts can't be negative", field=name)
    if not any(amounts[name] for name in AMOUNTS):
        raise Invalid("note_empty", "Give the note's taxable value or tax", field="taxable_value")
    if kind == "credit":
        left = _left(uow, review_id)
        for name in AMOUNTS:
            if amounts[name] > left[name]:
                raise Invalid("credit_note_too_large",
                              f"This is more than is left on the bill ({left[name]})", field=name)
    key = _fold(number)
    fy = fy_of(note_date)
    note_id = uuid7()
    try:
        with uow.tx.begin_nested():
            uow.tx.execute(text(
                "insert into imports.purchase_notes (id, business_id, review_id, kind, supplier_gstin, note_number,"
                " note_key, fy, note_date, taxable_value, igst, cgst, sgst, cess, created_by) values (:i, :b, :r, :k,"
                " :g, :n, :nk, :fy, :d, :tv, :ig, :cg, :sg, :ce, :me)"),
                {"i": note_id, "b": uow.principal.business_id, "r": review_id, "k": kind, "g": supplier, "n": number,
                 "nk": key, "fy": fy, "d": note_date, "tv": amounts["taxable_value"], "ig": amounts["igst"],
                 "cg": amounts["cgst"], "sg": amounts["sgst"], "ce": amounts["cess"], "me": uow.principal.user_id})
    except IntegrityError as exc:
        if "purchase_notes_one_number" not in str(exc.orig):
            raise
        raise Conflict("purchase_note_exists",
                       "You have already added this note from this supplier", field="note_number") from exc
    audit.record(uow, "imports.purchase_note_added", "purchase_note", note_id,
                 data={"note_id": str(note_id), "review_id": str(review_id), "kind": kind})
    row = uow.tx.execute(text(f"select {_COLUMNS} from imports.purchase_notes where id = :i and business_id = :b"),
                         {"i": note_id, "b": uow.principal.business_id}).one()
    return Note(*row)
