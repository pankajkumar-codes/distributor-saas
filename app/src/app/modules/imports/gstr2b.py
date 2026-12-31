"""GSTR-2B matching (#597, D-136): the GSTR-2B JSON a business downloads from the GST portal, compared with the purchase
bills it confirmed. Spec: docs/GSTR2B_MATCHING.md; GST CA expert answer: team/program-lead/ca-gstr2b-matching-ims-answer-v1.md.

Off until refdata `purchases.gstr2b.enabled` is true: every route checks `enabled` first and answers 404 while it is off.

A file arrives like a purchase bill (a presigned POST, then `complete` queues a read job). The job reads the JSON with
`parse`, a pure function that refuses anything it does not recognise rather than guessing (CLAUDE.md 10, 12): the field
names follow GSTN's published GSTR-2B layout, checked against one real download for `b2b` and `cdnr` (#609, see the
spec); `b2ba` and `cdnra` are still unverified (OQ-2B-1). Files
and records are kept; records are insert-only. Matching (`match`) is pure too and runs when the screen asks, so a bill
confirmed later is matched without rewriting anything. Kartaa only suggests an IMS action; it never acts on the portal.

Values read never reach a log or an audit row from here; only ids, counts and the period do.
"""

import hashlib
import json
import re
import uuid
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import text

from app.modules.business.interface import add_months, fy_of, fy_start, get_profile
from app.modules.refdata import value_on
from platform_common import audit, storage
from platform_common.errors import Conflict, Deny, Invalid
from platform_common.ids import uuid7
from platform_common.uow import UnitOfWork

from . import purchases
from .reading import MB

MAX_FILE_NAME = purchases.MAX_FILE_NAME
NUMBER_WIDTH = 40  # imports.gstr2b_records.doc_number, as wide as a purchase bill's number
NAME_WIDTH = 200  # imports.gstr2b_records.supplier_name
HEADS = ("taxable_value", "igst", "cgst", "sgst", "cess")
TAX_HEADS = ("igst", "cgst", "sgst", "cess")
# The amount fields GSTN's layout names; the GSTR-2A style names are accepted too.
_HEAD_FIELDS = {"taxable_value": ("txval",), "igst": ("igst", "iamt"), "cgst": ("cgst", "camt"),
                "sgst": ("sgst", "samt"), "cess": ("cess", "csamt")}
# section -> (list of documents under each supplier, number field, original number field)
SECTIONS = {"b2b": ("inv", "inum", None), "b2ba": ("inv", "inum", "oinum"),
            "cdnr": ("nt", "ntnum", None), "cdnra": ("nt", "ntnum", "ontnum")}
NOTE_TYPES = {"C": "credit", "D": "debit"}
REJECT_MESSAGES = {
    "not_json": "This file isn't a JSON file. On the GST portal, download GSTR-2B as JSON and upload that file.",
    "not_gstr2b": "This doesn't look like a GSTR-2B JSON file from the GST portal, or it has fields we don't know yet.",
    "other_gstin": "This GSTR-2B is for another GSTIN. Upload the file for this business's GSTIN.",
    "no_gstin": "Add your GSTIN in Business setup before you upload a GSTR-2B.",
    "too_many_records": "This GSTR-2B has more records than we can match at once. Contact support.",
    "already_uploaded": "You have already uploaded this exact file.",
    "upload_changed": "The file in storage isn't the one you chose. Upload it again.",
    "read_failed": "We couldn't read this file. Try uploading it again, or contact support.",
    "not_allowed": "Whoever started this upload can no longer upload files.",
}
_GSTIN = re.compile(r"^[0-9]{2}[0-9A-Z]{13}$")
_DATE = re.compile(r"^(?P<d>[0-9]{2})-(?P<m>[0-9]{2})-(?P<y>[0-9]{4})$")
_PERIOD = re.compile(r"^(?P<m>0[1-9]|1[0-2])(?P<y>[0-9]{4})$")
_LEADING_ZEROS = re.compile(r"(?<![0-9])0+(?=[0-9])")


def enabled(uow: UnitOfWork, today: date) -> bool:
    return value_on(uow.tx, "purchases.gstr2b.enabled", today) is True


def require_enabled(uow: UnitOfWork, today: date) -> None:
    if not enabled(uow, today):
        raise Deny("not_found")


# ---- reading the portal's JSON (pure) -------------------------------------------------------------------------------


class Refused(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Record:
    position: int
    section: str
    doc_type: str  # invoice | credit | debit
    supplier_gstin: str
    supplier_name: str | None
    doc_number: str
    doc_key: str
    original_number: str | None
    doc_date: date
    fy: str
    doc_value: Decimal | None
    place_of_supply: str | None
    reverse_charge: bool
    itc_available: bool
    itc_reason: str | None
    taxable_value: Decimal
    igst: Decimal
    cgst: Decimal
    sgst: Decimal
    cess: Decimal
    supplier_period: str | None = None
    supplier_filed_on: date | None = None

    @property
    def tax(self) -> Decimal:
        return self.igst + self.cgst + self.sgst + self.cess


@dataclass(frozen=True)
class Parsed:
    period: str  # YYYY-MM
    generated_on: date | None
    records: list[Record]
    other_counts: dict[str, int]


def fold(number: str) -> str:
    """The number as purchase bills fold it (purchases._fold): spaces removed, upper case."""
    return "".join(number.split()).upper()


def loose(key: str) -> str:
    """A folded number with punctuation and leading zeros also dropped, for a possible match only."""
    return _LEADING_ZEROS.sub("", re.sub(r"[^0-9A-Z]", "", key))


def _date(value) -> date:
    m = _DATE.match(value) if isinstance(value, str) else None
    if not m:
        raise Refused("not_gstr2b")
    try:
        return date(int(m["y"]), int(m["m"]), int(m["d"]))
    except ValueError:
        raise Refused("not_gstr2b") from None


def _maybe_date(value) -> date | None:
    try:
        return _date(value)
    except Refused:
        return None


def _period(value) -> str:
    m = _PERIOD.match(value) if isinstance(value, str) else None
    if not m:
        raise Refused("not_gstr2b")
    return f"{m['y']}-{m['m']}"


def _maybe_period(value) -> str | None:
    try:
        return _period(value)
    except Refused:
        return None


def _amount(doc: dict, names: tuple[str, ...]) -> Decimal:
    for name in names:
        if name in doc:
            v = doc[name]
            if isinstance(v, bool) or not isinstance(v, (Decimal, int, str)):
                raise Refused("not_gstr2b")
            try:
                out = Decimal(str(v).strip())
            except InvalidOperation:
                raise Refused("not_gstr2b") from None
            if not out.is_finite():
                raise Refused("not_gstr2b")
            return out
    return Decimal()


def _flag(value) -> bool:
    if value not in ("Y", "N"):
        raise Refused("not_gstr2b")
    return value == "Y"


def _text(value, width: int) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise Refused("not_gstr2b")
    out = " ".join(value.split())
    return out[:width] or None


def _constant(_name):
    raise ValueError("not a number")  # NaN and Infinity are not JSON numbers


def _count(items) -> int:
    """How many documents a section we do not match holds: an entry's own list of documents, or the entry itself."""
    if not isinstance(items, list):
        return 0
    n = 0
    for item in items:
        inner = [v for v in item.values() if isinstance(v, list)] if isinstance(item, dict) else []
        n += sum(len(v) for v in inner) if inner else 1
    return n


def parse(content: bytes, business_gstin: str, max_records: int) -> Parsed:
    """The records of one GSTR-2B JSON file, or Refused with a reason code (REJECT_MESSAGES)."""
    try:
        doc = json.loads(content.decode("utf-8-sig"), parse_float=Decimal, parse_constant=_constant)
    except (ValueError, UnicodeDecodeError):
        raise Refused("not_json") from None
    except RecursionError:  # lists inside lists, deeper than Python reads. How deep that is depends on the machine's stack
        raise Refused("not_gstr2b") from None  # (3.15), so the code is the one the checks below give a depth it can read
    data = doc.get("data", doc) if isinstance(doc, dict) else None
    if not isinstance(data, dict) or not isinstance(data.get("docdata"), dict) or "rtnprd" not in data:
        raise Refused("not_gstr2b")
    gstin = data.get("gstin")
    if not isinstance(gstin, str) or gstin.strip().upper() != business_gstin:
        raise Refused("other_gstin")
    period = _period(data["rtnprd"])
    docdata = data["docdata"]
    records: list[Record] = []
    for section, (list_name, number_field, original_field) in SECTIONS.items():
        suppliers = docdata.get(section) or []
        if not isinstance(suppliers, list):
            raise Refused("not_gstr2b")
        for supplier in suppliers:
            if not isinstance(supplier, dict) or not isinstance(supplier.get(list_name) or [], list):
                raise Refused("not_gstr2b")
            ctin = supplier.get("ctin")
            ctin = ctin.strip().upper() if isinstance(ctin, str) else ""
            if not _GSTIN.match(ctin):
                raise Refused("not_gstr2b")
            name = _text(supplier.get("trdnm"), NAME_WIDTH)
            supplier_period = _maybe_period(supplier.get("supprd"))
            filed_on = _maybe_date(supplier.get("supfildt"))
            for d in supplier.get(list_name) or []:
                if len(records) >= max_records:
                    raise Refused("too_many_records")
                records.append(_record(d, len(records) + 1, section, number_field, original_field, ctin, name,
                                       supplier_period, filed_on))
    other = {k: _count(v) for k, v in docdata.items() if k not in SECTIONS}
    return Parsed(period, _maybe_date(data.get("gendt")), records, {k: v for k, v in sorted(other.items()) if v})


def _record(d, position: int, section: str, number_field: str, original_field: str | None, ctin: str,
            name: str | None, supplier_period: str | None, filed_on: date | None) -> Record:
    if not isinstance(d, dict):
        raise Refused("not_gstr2b")
    number = _text(d.get(number_field), NUMBER_WIDTH + 1)
    if number is None or len(number) > NUMBER_WIDTH:
        raise Refused("not_gstr2b")
    if section in ("cdnr", "cdnra"):
        doc_type = NOTE_TYPES.get(d.get("typ"))
        if doc_type is None:
            raise Refused("not_gstr2b")
    else:
        doc_type = "invoice"
    original = _text(d.get(original_field), NUMBER_WIDTH) if original_field else None
    day = _date(d.get("dt"))
    pos = d.get("pos")
    pos = pos if isinstance(pos, str) and re.fullmatch(r"[0-9]{2}", pos) else None
    reason = _text(d.get("rsn"), NUMBER_WIDTH)
    amounts = {h: _amount(d, names) for h, names in _HEAD_FIELDS.items()}
    value = _amount(d, ("val",)) if "val" in d else None
    return Record(position=position, section=section, doc_type=doc_type, supplier_gstin=ctin, supplier_name=name,
                  doc_number=number, doc_key=fold(number), original_number=original, doc_date=day, fy=fy_of(day),
                  doc_value=value, place_of_supply=pos, reverse_charge=_flag(d.get("rev", "N")),
                  itc_available=_flag(d.get("itcavl")), itc_reason=reason, supplier_period=supplier_period,
                  supplier_filed_on=filed_on, **amounts)


# ---- matching (pure) ------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Bill:
    """A confirmed purchase bill, or a supplier note recorded on one, with its amounts summed."""

    kind: str  # bill | credit | debit
    id: uuid.UUID  # the review, or the note
    review_id: uuid.UUID | None  # the bill the screen links to; None for a note without a bill in Kartaa (#890)
    supplier_gstin: str
    supplier_name: str | None
    number: str
    key: str
    fy: str
    doc_date: date
    reverse_charge: bool
    taxable_value: Decimal
    igst: Decimal
    cgst: Decimal
    sgst: Decimal
    cess: Decimal

    @property
    def tax(self) -> Decimal:
        return self.igst + self.cgst + self.sgst + self.cess


@dataclass(frozen=True)
class Result:
    record: Record
    status: str  # matched | date_differs | amounts_differ | possible | only_in_2b | itc_not_available
    ims: str  # the suggested IMS action's code; the screen words it (web/src/screens/gstr2b)
    bill: Bill | None = None
    differs: tuple[str, ...] = ()  # heads outside the tolerance, and "tax_type" for IGST against CGST + SGST
    at_risk: Decimal = Decimal()


@dataclass(frozen=True)
class Match:
    results: list[Result]
    missing: list[Bill]  # bills and notes in no current GSTR-2B
    at_risk: Decimal = field(default=Decimal())


def _family(doc_type: str) -> str:
    return {"invoice": "bill", "credit": "credit", "debit": "debit"}[doc_type]


def _families(doc_type: str) -> tuple[str, ...]:
    """What a GSTR-2B document may match, in order: a debit note matches a recorded supplier debit note, or else a bill
    the business confirmed as an ordinary purchase (spec section 5)."""
    return ("debit", "bill") if doc_type == "debit" else (_family(doc_type),)


def _differs(r: Record, b: Bill, tolerance: Decimal) -> tuple[str, ...]:
    out = [h for h in HEADS if abs(getattr(r, h) - getattr(b, h)) > tolerance]
    if (r.igst > 0) != (b.igst > 0) or ((r.cgst + r.sgst) > 0) != ((b.cgst + b.sgst) > 0):
        out.append("tax_type")  # never matched: one side is inter-state, the other intra-state (CA answer 1)
    return tuple(out)


def _shortfall(r: Record, b: Bill) -> Decimal:
    """The bill's tax above GSTR-2B's, head by head: the part that cannot be claimed this month."""
    return sum((max(getattr(b, h) - getattr(r, h), Decimal()) for h in TAX_HEADS), Decimal())


def match(records: list[Record], bills: list[Bill], tolerance: Decimal, *, period_end: date, seen: set,
          earliest: date) -> Match:
    """Each GSTR-2B record's result and suggested IMS action, and the bills in no current GSTR-2B.

    `seen` holds (gstin, fy, key, family) of every record in the business's other current GSTR-2B files, so a bill
    reported in an earlier month is not listed as missing. Missing bills are those dated from `earliest` to
    `period_end`."""
    index: dict[tuple, Bill] = {}
    for b in bills:
        index.setdefault((b.supplier_gstin, b.fy, b.key, b.kind), b)
    found: list[Bill | None] = []
    used: set[uuid.UUID] = set()
    for r in records:
        bill = next((index[k] for f in _families(r.doc_type)
                     if (k := (r.supplier_gstin, r.fy, r.doc_key, f)) in index), None)
        found.append(bill)
        if bill is not None:
            used.add(bill.id)

    def gone(b: Bill) -> bool:
        return b.id in used or (b.supplier_gstin, b.fy, b.key, b.kind) in seen

    by_loose: dict[tuple, list[Bill]] = {}
    for b in bills:
        if not gone(b):
            by_loose.setdefault((b.supplier_gstin, b.fy, loose(b.key), b.kind), []).append(b)
    results: list[Result] = []
    offered: set[uuid.UUID] = set()
    for r, bill in zip(records, found):
        result = _one(r, bill, tolerance)
        if bill is None and r.itc_available:  # an ITC-not-available record offers no bill: it stays missing, at risk
            candidates = [b for f in _families(r.doc_type)
                          for b in by_loose.get((r.supplier_gstin, r.fy, loose(r.doc_key), f), [])
                          if b.id not in offered and not _differs(r, b, tolerance)]
            if candidates:
                offered.add(candidates[0].id)
                result = replace(result, status="possible", bill=candidates[0], ims="check_number")
        elif bill is None:
            result = replace(result, status="itc_not_available", ims="no_ims_itc")
        results.append(_override(result))
    missing = [b for b in bills if earliest <= b.doc_date <= period_end and b.id not in offered and not gone(b)]
    missing.sort(key=lambda b: (b.doc_date, b.supplier_gstin, b.key))
    risk = sum((x.at_risk for x in results), Decimal()) + sum((b.tax for b in missing if b.kind != "credit"), Decimal())
    return Match(results, missing, risk)


def _one(r: Record, bill: Bill | None, tolerance: Decimal) -> Result:
    credit = r.doc_type == "credit"
    if bill is None:
        return Result(r, "only_in_2b", "ask_supplier_credit" if credit else "pending_find_bill")
    if not r.itc_available:
        return Result(r, "itc_not_available", "no_ims_itc", bill, (), Decimal() if credit else bill.tax)
    differs = _differs(r, bill, tolerance)
    if differs:
        if credit:
            return Result(r, "amounts_differ", "ask_supplier_credit", bill, differs)
        if "tax_type" in differs:
            ims = "pending_tax_type"
        else:
            ims = "pending_higher" if r.tax > bill.tax else "accept_lower"
        return Result(r, "amounts_differ", ims, bill, differs, _shortfall(r, bill))
    if r.doc_date != bill.doc_date:
        return Result(r, "date_differs", "accept_if_same", bill)
    return Result(r, "matched", "accept_credit" if credit else "accept", bill)


def _override(result: Result) -> Result:
    """Reverse-charge and ITC-not-available records never reach IMS (IMS FAQ 17; IMS manual note 2)."""
    if not result.record.itc_available:
        return replace(result, ims="no_ims_itc")
    if result.record.reverse_charge:
        return replace(result, ims="no_ims_rcm")
    return result


# ---- files ----------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class G2bFile:
    id: uuid.UUID
    file_name: str
    size_bytes: int
    status: str
    reject_reason: str | None
    s3_key: str
    period: str | None
    generated_on: date | None
    record_count: int | None
    other_counts: dict
    created_at: datetime

    @property
    def reject_message(self) -> str | None:
        return None if self.reject_reason is None else REJECT_MESSAGES.get(self.reject_reason, REJECT_MESSAGES["read_failed"])


_COLUMNS = ("id, file_name, size_bytes, status, reject_reason, s3_key, period, generated_on, record_count, other_counts,"
            " created_at")


def _business(uow: UnitOfWork) -> uuid.UUID:
    return uow.principal.business_id


def get_file(uow: UnitOfWork, file_id: uuid.UUID, *, lock: bool = False) -> G2bFile:
    row = uow.tx.execute(text(f"select {_COLUMNS} from imports.gstr2b_files where id = :f and business_id = :b"
                              + (" for update" if lock else "")), {"f": file_id, "b": _business(uow)}).one_or_none()
    if row is None:
        raise Deny("not_found")  # unknown, or another business's file
    return G2bFile(*row)


def list_files(uow: UnitOfWork, limit: int) -> list[G2bFile]:
    rows = uow.tx.execute(text(f"select {_COLUMNS} from imports.gstr2b_files where business_id = :b"
                               " order by created_at desc, id desc limit :n"), {"b": _business(uow), "n": limit}).all()
    return [G2bFile(*r) for r in rows]


def start(uow: UnitOfWork, file_name: str, size_bytes: int, today: date) -> G2bFile:
    name = (file_name or "").strip()
    if not name or len(name) > MAX_FILE_NAME or not name.isprintable():
        raise Invalid("file_name_invalid", "Give the file's name", field="file_name")
    if not name.lower().endswith(".json"):
        raise Invalid("file_type_not_allowed", "Upload the GSTR-2B JSON file from the GST portal", field="file_name")
    most = int(value_on(uow.tx, "imports.max_file_bytes", today))
    if isinstance(size_bytes, bool) or not isinstance(size_bytes, int) or not 0 < size_bytes <= most:
        raise Invalid("file_too_large", f"The file can be at most {most // MB} MB", field="size_bytes")
    file_id = uuid7()
    uow.tx.execute(
        text("insert into imports.gstr2b_files (id, business_id, s3_key, file_name, size_bytes, created_by)"
             " values (:i, :b, :k, :n, :z, :me)"),
        {"i": file_id, "b": _business(uow), "k": storage.key_for(_business(uow), "uploads", file_id), "n": name,
         "z": size_bytes, "me": uow.principal.user_id})
    return get_file(uow, file_id)


def received(uow: UnitOfWork, file_id: uuid.UUID, today: date) -> G2bFile:
    """The complete route: the store is asked, never the client. Calling it again returns the file unchanged."""
    f = get_file(uow, file_id, lock=True)
    if f.status == "rejected":
        raise Conflict("upload_closed", "This upload was closed. Upload the file again")
    if f.status != "pending":
        return f
    info = storage.get_store().head(_business(uow), storage.check_key(_business(uow), f.s3_key))
    if info is None:
        raise Conflict("upload_not_received", "The file hasn't finished uploading. Upload it again")
    if info.size != f.size_bytes:
        raise Conflict("upload_size_mismatch", "The uploaded file isn't the one you chose. Upload it again")
    _set(uow, file_id, status="received")
    audit.record(uow, "imports.gstr2b_file_received", "gstr2b_file", file_id, data={"file_id": str(file_id)})
    return get_file(uow, file_id)


def _set(uow: UnitOfWork, file_id: uuid.UUID, **cols) -> None:
    sets = ", ".join(f"{k} = :{k}" for k in cols)
    uow.tx.execute(text(f"update imports.gstr2b_files set {sets}, updated_at = now() where id = :f and business_id = :b"),
                   {**cols, "f": file_id, "b": _business(uow)})


def reject(uow: UnitOfWork, file_id: uuid.UUID, reason: str) -> None:
    _set(uow, file_id, status="rejected", reject_reason=reason)
    audit.record(uow, "imports.gstr2b_file_rejected", "gstr2b_file", file_id,
                 data={"file_id": str(file_id), "reason": reason})


def process(uow: UnitOfWork, file_id: uuid.UUID, today: date) -> G2bFile:
    """The read job's body, in the job's transaction: a crash leaves the file received and the retry starts again."""
    f = get_file(uow, file_id, lock=True)
    if f.status in ("read", "rejected"):
        return f  # a redelivery
    content = storage.get_store().get_bytes(_business(uow), storage.check_key(_business(uow), f.s3_key))
    if len(content) != f.size_bytes:
        reject(uow, file_id, "upload_changed")
        return get_file(uow, file_id)
    sha = hashlib.sha256(content).hexdigest()
    if uow.tx.execute(text("select 1 from imports.gstr2b_files where business_id = :b and checksum_sha256 = :s"
                           " and status = 'read' and id <> :f"), {"b": _business(uow), "s": sha, "f": file_id}).first():
        reject(uow, file_id, "already_uploaded")
        return get_file(uow, file_id)
    profile = get_profile(uow.tx)
    if profile is None or not profile.gstin:
        reject(uow, file_id, "no_gstin")
        return get_file(uow, file_id)
    try:
        parsed = parse(content, profile.gstin, int(value_on(uow.tx, "purchases.gstr2b.max_records", today)))
    except Refused as refused:
        reject(uow, file_id, refused.code)
        return get_file(uow, file_id)
    _set(uow, file_id, status="read", checksum_sha256=sha, period=parsed.period, generated_on=parsed.generated_on,
         record_count=len(parsed.records), other_counts=json.dumps(parsed.other_counts))
    if parsed.records:
        uow.tx.execute(
            text("insert into imports.gstr2b_records (id, business_id, file_id, position, section, doc_type,"
                 " supplier_gstin, supplier_name, doc_number, doc_key, original_number, doc_date, fy, doc_value,"
                 " place_of_supply, reverse_charge, itc_available, itc_reason, taxable_value, igst, cgst, sgst, cess,"
                 " supplier_period, supplier_filed_on) values (:id, :b, :f, :position, :section, :doc_type,"
                 " :supplier_gstin, :supplier_name, :doc_number, :doc_key, :original_number, :doc_date, :fy, :doc_value,"
                 " :place_of_supply, :reverse_charge, :itc_available, :itc_reason, :taxable_value, :igst, :cgst, :sgst,"
                 " :cess, :supplier_period, :supplier_filed_on)"),
            [{**r.__dict__, "id": uuid7(), "b": _business(uow), "f": file_id} for r in parsed.records])
    audit.record(uow, "imports.gstr2b_file_read", "gstr2b_file", file_id,
                 data={"file_id": str(file_id), "period": parsed.period, "records": len(parsed.records)})
    return get_file(uow, file_id)


# ---- the report -----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Report:
    file: G2bFile
    replaced: list[G2bFile]
    match: Match


def _current_files(uow: UnitOfWork) -> dict[str, uuid.UUID]:
    """The latest read file of each period: the one matched."""
    rows = uow.tx.execute(text("select distinct on (period) period, id from imports.gstr2b_files"
                               " where business_id = :b and status = 'read' order by period, created_at desc, id desc"),
                          {"b": _business(uow)}).all()
    return {p: i for p, i in rows}


def periods(uow: UnitOfWork) -> list[tuple[G2bFile, int]]:
    """Each period's current file, latest period first, with how many earlier files it replaced."""
    current = _current_files(uow)
    counts = dict(uow.tx.execute(text("select period, count(*) from imports.gstr2b_files where business_id = :b"
                                      " and status = 'read' group by period"), {"b": _business(uow)}).all())
    out = [(get_file(uow, i), counts[p] - 1) for p, i in current.items()]
    return sorted(out, key=lambda x: x[0].period or "", reverse=True)


def _records(uow: UnitOfWork, file_id: uuid.UUID) -> list[Record]:
    rows = uow.tx.execute(text(
        "select position, section, doc_type, supplier_gstin, supplier_name, doc_number, doc_key, original_number,"
        " doc_date, fy, doc_value, place_of_supply, reverse_charge, itc_available, itc_reason, taxable_value, igst, cgst,"
        " sgst, cess, supplier_period, supplier_filed_on from imports.gstr2b_records"
        " where business_id = :b and file_id = :f order by position"), {"b": _business(uow), "f": file_id}).all()
    return [Record(**r._mapping) for r in rows]


def _bills(uow: UnitOfWork) -> list[Bill]:
    b = {"b": _business(uow)}
    reviews = uow.tx.execute(text(
        "select 'bill', r.id, r.id, r.supplier_gstin, r.supplier_name, r.doc_number, r.doc_key, r.fy, r.doc_date,"
        " r.reverse_charge, coalesce(sum(l.taxable_value), 0), coalesce(sum(l.igst), 0), coalesce(sum(l.cgst), 0),"
        " coalesce(sum(l.sgst), 0), coalesce(sum(l.cess), 0)"
        " from imports.purchase_reviews r left join imports.purchase_review_lines l"
        " on l.review_id = r.id and l.business_id = r.business_id"
        " where r.business_id = :b and r.decision = 'confirmed' group by r.id"), b).all()
    notes = uow.tx.execute(text(
        "select n.kind, n.id, n.review_id, n.supplier_gstin, coalesce(r.supplier_name, n.supplier_name), n.note_number,"
        " n.note_key, n.fy, n.note_date, coalesce(r.reverse_charge, n.reverse_charge), n.taxable_value, n.igst, n.cgst,"
        " n.sgst, n.cess from imports.purchase_notes n left join imports.purchase_reviews r on r.id = n.review_id"
        " and r.business_id = n.business_id"  # #890: a note may have no bill in Kartaa
        " where n.business_id = :b and (n.review_id is null or r.decision = 'confirmed')"), b).all()
    return [Bill(*row) for row in [*reviews, *notes]]


def _seen(uow: UnitOfWork, files: list[uuid.UUID]) -> set:
    if not files:
        return set()
    rows = uow.tx.execute(text("select distinct supplier_gstin, fy, doc_key, doc_type from imports.gstr2b_records"
                               " where business_id = :b and file_id = any(:f)"), {"b": _business(uow), "f": files}).all()
    return {(g, fy, k, f) for g, fy, k, t in rows for f in _families(t)}


def period_end(period: str) -> date:
    year, month = period.split("-")
    first = date(int(year), int(month), 1)
    return date.fromordinal(add_months(first, 1).toordinal() - 1)


def report(uow: UnitOfWork, period: str, today: date) -> Report:
    if not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", period or ""):
        raise Deny("not_found")
    current = _current_files(uow)
    if period not in current:
        raise Deny("not_found")
    file = get_file(uow, current[period])
    replaced = [G2bFile(*r) for r in uow.tx.execute(text(
        f"select {_COLUMNS} from imports.gstr2b_files where business_id = :b and status = 'read' and period = :p"
        " and id <> :f order by created_at desc"), {"b": _business(uow), "p": period, "f": file.id}).all()]
    end = period_end(period)
    earliest = fy_start(add_months(fy_start(end), -1))  # the start of the previous financial year
    tolerance = Decimal(str(value_on(uow.tx, "purchases.gstr2b.match_tolerance", today)))
    others = [i for p, i in current.items() if p != period]
    found = match(_records(uow, file.id), _bills(uow), tolerance, period_end=end, seen=_seen(uow, others),
                  earliest=earliest)
    return Report(file, replaced, found)
