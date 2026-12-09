"""Marketplace payout files (#647, docs/PAYOUTS.md): the payments report a marketplace gives a seller, kept line by line
beside the GST data. Meesho's "Payments to date" (`payouts_meesho`) and Flipkart's "Settled transactions" (`payouts_flipkart`) are read.

Off until refdata `payouts.enabled` is true: every route checks `enabled` first and answers 404 while it is off.

A file arrives like a GSTR-2B file (a presigned POST, then `complete` queues a read job). The job reads it with the
pure reader and stores every line as read; lines are insert-only. The month summary is computed when asked: for each
(marketplace, sub-order, transaction) it takes the line from the latest read file that has it, so overlapping
downloads count once and a later download's amounts win, and held lines are in no total.

A payout is never a sale, an invoice or revenue (CLAUDE.md 11): nothing in GST filing reads these records, and they
change nothing there. Values read never reach a log or an audit row from here; only ids, counts and dates do.
"""

import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import text

from app.modules.business.interface import add_months
from app.modules.refdata import value_on
from platform_common import audit, storage
from platform_common.errors import Conflict, Deny, Invalid
from platform_common.ids import uuid7
from platform_common.uow import UnitOfWork

from . import payouts_amazon, payouts_flipkart, payouts_meesho, purchases
from .reading import MB

# Each marketplace Kartaa can read payout files from, and its reader.
READERS = {payouts_meesho.MARKETPLACE: payouts_meesho, payouts_flipkart.MARKETPLACE: payouts_flipkart,
           payouts_amazon.MARKETPLACE: payouts_amazon}

MAX_FILE_NAME = purchases.MAX_FILE_NAME
FLAG = "payouts.enabled"
REJECT_MESSAGES = {
    "file_type": "Upload the zip, Excel or CSV file you downloaded from the marketplace's payments page.",
    "bad_zip": "This zip should hold one Excel file, as the marketplace gives it. Download it again and upload it as"
               " it is.",
    "not_meesho_payments": "This isn't a Meesho payments file. On Meesho, open Payments, download Payments to date and"
                           " upload that file.",
    "not_flipkart_settlement": "This isn't a Flipkart settlement file. On Flipkart Seller Hub, open Payments, download"
                               " the settled transactions report and upload that file.",
    "layout_changed": "This payments file isn't in the layout we know. It may have changed. Contact support, so"
                      " we can check it before reading it.",
    "wrong_marketplace_meesho": "This is a Meesho payments file. Upload it again and choose Meesho.",
    "not_amazon_transactions": "This isn't an Amazon Transaction report. In Seller Central, open Reports, Payments,"
                               " Date Range Reports, generate a Transaction report and upload that CSV.",
    "wrong_marketplace_amazon": "This is an Amazon Transaction report. Upload it again and choose Amazon.",
    "wrong_marketplace_flipkart": "This is a Flipkart settlement file. Upload it again and choose Flipkart.",
    "too_many_lines": "This file has more lines than we can read at once. Download a shorter date range.",
    "already_uploaded": "You have already uploaded this exact file.",
    "upload_changed": "The file in storage isn't the one you chose. Upload it again.",
    "read_failed": "We couldn't read this file. Try uploading it again, or contact support.",
    "not_allowed": "Whoever started this upload can no longer upload files.",
}
HOLD_MESSAGES = {
    "bad_amount": "An amount on this line isn't a number.",
    "bad_date": "A date on this line isn't a date.",
    "no_sub_order": "This line has no sub-order or order item number we recognise.",
    "no_transaction": "This line has no Transaction ID or NEFT ID.",
    "no_payment_date": "This line has no payment date.",
    "no_settlement": "This line has no settlement amount.",
    "parts_dont_add_up": "The settlement amount isn't the sum of its parts on this line.",
    "same_line_twice": "This order line appears twice in the same payment in this file.",
}
HEADS = ("final_settlement", "sale_amount", "return_amount", "fees", "tcs", "tds", "compensation", "claims", "recovery")


def enabled(uow: UnitOfWork, today: date) -> bool:
    return value_on(uow.tx, FLAG, today) is True


def require_enabled(uow: UnitOfWork, today: date) -> None:
    if not enabled(uow, today):
        raise Deny("not_found")


@dataclass(frozen=True)
class PayoutFile:
    id: uuid.UUID
    file_name: str
    size_bytes: int
    marketplace: str
    report: str
    status: str
    reject_reason: str | None
    s3_key: str
    period_from: date | None
    period_to: date | None
    line_count: int | None
    held_count: int | None
    other_counts: dict
    created_at: datetime

    @property
    def reject_message(self) -> str | None:
        return None if self.reject_reason is None else REJECT_MESSAGES.get(self.reject_reason, REJECT_MESSAGES["read_failed"])


_COLUMNS = ("id, file_name, size_bytes, marketplace, report, status, reject_reason, s3_key, period_from, period_to,"
            " line_count, held_count, other_counts, created_at")
_LINE_COLUMNS = ("l.id, l.file_id, l.row_number, l.marketplace, l.sub_order, l.transaction_id, l.payment_date,"
                 " l.order_date, l.dispatch_date, l.status, l.price_type, l.order_source, l.sku, l.catalog_id,"
                 " l.gst_percent, l.quantity, l.final_settlement, l.sale_amount, l.return_amount, l.fees, l.tcs, l.tds,"
                 " l.compensation, l.claims, l.recovery, l.parts, l.reasons, l.hold, l.order_id")


def _business(uow: UnitOfWork) -> uuid.UUID:
    return uow.principal.business_id


def get_file(uow: UnitOfWork, file_id: uuid.UUID, *, lock: bool = False) -> PayoutFile:
    row = uow.tx.execute(text(f"select {_COLUMNS} from imports.payout_files where id = :f and business_id = :b"
                              + (" for update" if lock else "")), {"f": file_id, "b": _business(uow)}).one_or_none()
    if row is None:
        raise Deny("not_found")  # unknown, or another business's file
    return PayoutFile(*row)


def list_files(uow: UnitOfWork, limit: int) -> list[PayoutFile]:
    rows = uow.tx.execute(text(f"select {_COLUMNS} from imports.payout_files where business_id = :b"
                               " order by created_at desc, id desc limit :n"), {"b": _business(uow), "n": limit}).all()
    return [PayoutFile(*r) for r in rows]


def start(uow: UnitOfWork, marketplace: str, file_name: str, size_bytes: int, today: date) -> PayoutFile:
    if marketplace not in READERS:
        raise Invalid("marketplace_not_supported", "Only Meesho, Flipkart and Amazon payment files can be read so far",
                      field="marketplace")
    name = (file_name or "").strip()
    if not name or len(name) > MAX_FILE_NAME or not name.isprintable():
        raise Invalid("file_name_invalid", "Give the file's name", field="file_name")
    if not name.lower().endswith((".zip", ".xlsx", ".csv")):
        raise Invalid("file_type_not_allowed", REJECT_MESSAGES["file_type"], field="file_name")
    most = int(value_on(uow.tx, "imports.max_file_bytes", today))
    if isinstance(size_bytes, bool) or not isinstance(size_bytes, int) or not 0 < size_bytes <= most:
        raise Invalid("file_too_large", f"The file can be at most {most // MB} MB", field="size_bytes")
    file_id = uuid7()
    uow.tx.execute(
        text("insert into imports.payout_files (id, business_id, s3_key, file_name, size_bytes, marketplace, report,"
             " created_by) values (:i, :b, :k, :n, :z, :m, :r, :me)"),
        {"i": file_id, "b": _business(uow), "k": storage.key_for(_business(uow), "uploads", file_id), "n": name,
         "z": size_bytes, "m": marketplace, "r": READERS[marketplace].REPORT, "me": uow.principal.user_id})
    return get_file(uow, file_id)


def received(uow: UnitOfWork, file_id: uuid.UUID, today: date) -> PayoutFile:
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
    audit.record(uow, "imports.payout_file_received", "payout_file", file_id, data={"file_id": str(file_id)})
    return get_file(uow, file_id)


def _set(uow: UnitOfWork, file_id: uuid.UUID, **cols) -> None:
    sets = ", ".join(f"{k} = :{k}" for k in cols)
    uow.tx.execute(text(f"update imports.payout_files set {sets}, updated_at = now() where id = :f and business_id = :b"),
                   {**cols, "f": file_id, "b": _business(uow)})


def reject(uow: UnitOfWork, file_id: uuid.UUID, reason: str) -> None:
    _set(uow, file_id, status="rejected", reject_reason=reason)
    audit.record(uow, "imports.payout_file_rejected", "payout_file", file_id,
                 data={"file_id": str(file_id), "reason": reason})


def _other_marketplace(content: bytes, f: PayoutFile, limits: dict) -> str | None:
    """`wrong_marketplace_<name>` when a refused file is another marketplace's report that reads cleanly: the seller
    picked the wrong marketplace. The file is still refused; they upload it again under the right one."""
    for name, reader in READERS.items():
        if name == f.marketplace:
            continue
        try:
            reader.parse(content, f.file_name, **limits)
        except payouts_meesho.Refused:
            continue
        return f"wrong_marketplace_{name}"
    return None


def process(uow: UnitOfWork, file_id: uuid.UUID, today: date) -> PayoutFile:
    """The read job's body, in the job's transaction: a crash leaves the file received and the retry starts again."""
    f = get_file(uow, file_id, lock=True)
    if f.status in ("read", "rejected"):
        return f  # a redelivery
    content = storage.get_store().get_bytes(_business(uow), storage.check_key(_business(uow), f.s3_key))
    if len(content) != f.size_bytes:
        reject(uow, file_id, "upload_changed")
        return get_file(uow, file_id)
    sha = hashlib.sha256(content).hexdigest()
    if uow.tx.execute(text("select 1 from imports.payout_files where business_id = :b and checksum_sha256 = :s"
                           " and status = 'read' and id <> :f"), {"b": _business(uow), "s": sha, "f": file_id}).first():
        reject(uow, file_id, "already_uploaded")
        return get_file(uow, file_id)
    limits = {"max_lines": int(value_on(uow.tx, "payouts.max_lines", today)),
              "max_entries": int(value_on(uow.tx, "imports.zip.max_entries", today)),
              "max_inflate_bytes": int(value_on(uow.tx, "imports.zip.max_inflate_bytes", today))}
    try:
        parsed = READERS[f.marketplace].parse(content, f.file_name, **limits)
    except payouts_meesho.Refused as refused:  # the one Refused both readers raise
        reject(uow, file_id, _other_marketplace(content, f, limits) or refused.code)
        return get_file(uow, file_id)
    held = sum(1 for ln in parsed.lines if ln.hold)
    _set(uow, file_id, status="read", checksum_sha256=sha, period_from=parsed.period_from, period_to=parsed.period_to,
         line_count=len(parsed.lines), held_count=held, other_counts=json.dumps(parsed.other_counts))
    if parsed.lines:
        uow.tx.execute(
            text("insert into imports.payout_lines (id, business_id, file_id, row_number, marketplace, sub_order,"
                 " transaction_id, payment_date, order_date, dispatch_date, status, price_type, order_source, sku,"
                 " catalog_id, gst_percent, quantity, final_settlement, sale_amount, return_amount, fees, tcs, tds,"
                 " compensation, claims, recovery, parts, reasons, hold, order_id) values (:id, :b, :f, :row, :m, :sub_order,"
                 " :transaction_id, :payment_date, :order_date, :dispatch_date, :status, :price_type, :order_source,"
                 " :sku, :catalog_id, :gst_percent, :quantity, :final_settlement, :sale_amount, :return_amount, :fees,"
                 " :tcs, :tds, :compensation, :claims, :recovery, cast(:parts as jsonb), cast(:reasons as jsonb),"
                 " :hold, :order_id)"),
            [{**{k: v for k, v in ln.__dict__.items() if k != "row"}, "row": ln.row, "id": uuid7(),
              "b": _business(uow), "f": file_id, "m": f.marketplace, "parts": json.dumps(ln.parts),
              "reasons": json.dumps(ln.reasons)} for ln in parsed.lines])
    audit.record(uow, "imports.payout_file_read", "payout_file", file_id,
                 data={"file_id": str(file_id), "lines": len(parsed.lines), "held": held})
    return get_file(uow, file_id)


# ---- the month ------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PayoutLine:
    id: uuid.UUID
    file_id: uuid.UUID
    row_number: int
    marketplace: str
    sub_order: str | None
    transaction_id: str | None
    payment_date: date | None
    order_date: date | None
    dispatch_date: date | None
    status: str | None
    price_type: str | None
    order_source: str | None
    sku: str | None
    catalog_id: str | None
    gst_percent: Decimal | None
    quantity: Decimal | None
    final_settlement: Decimal | None
    sale_amount: Decimal | None
    return_amount: Decimal | None
    fees: Decimal | None
    tcs: Decimal | None
    tds: Decimal | None
    compensation: Decimal | None
    claims: Decimal | None
    recovery: Decimal | None
    parts: dict
    reasons: dict
    hold: str | None
    order_id: str | None  # Flipkart's Order ID; None for Meesho

    @property
    def hold_message(self) -> str | None:
        return None if self.hold is None else HOLD_MESSAGES.get(self.hold, HOLD_MESSAGES["bad_amount"])


@dataclass(frozen=True)
class Month:
    month: str  # YYYY-MM, by payment date
    marketplace: str
    totals: dict[str, Decimal]
    transactions: int  # distinct Transaction IDs (Meesho) or NEFT IDs (Flipkart): the payments into the bank
    lines: list[PayoutLine]  # the lines counted, newest payment first
    replaced: int  # lines in earlier files that a later file's line for the same sub-order and transaction replaced
    held: list[PayoutLine]  # lines paid this month that are in no total, from any file


_MONTH = re.compile(r"[0-9]{4}-(0[1-9]|1[0-2])")


def _bounds(month: str) -> tuple[date, date]:
    if not _MONTH.fullmatch(month or ""):
        raise Deny("not_found")
    year, mm = month.split("-")
    first = date(int(year), int(mm), 1)
    return first, add_months(first, 1)


def months(uow: UnitOfWork) -> list[tuple[str, str, int]]:
    """(month, marketplace, lines counted) for every month with a payout line, latest first."""
    rows = uow.tx.execute(text(
        "select to_char(l.payment_date, 'YYYY-MM') m, l.marketplace mk, count(distinct (l.sub_order, l.transaction_id))"
        " from imports.payout_lines l join imports.payout_files f on f.id = l.file_id and f.business_id = l.business_id"
        " where l.business_id = :b and f.status = 'read' and l.hold is null"
        " group by m, mk order by m desc, mk"), {"b": _business(uow)}).all()
    return [(m, mk, n) for m, mk, n in rows]


def month(uow: UnitOfWork, marketplace: str, month_text: str) -> Month:
    first, after = _bounds(month_text)
    if marketplace not in READERS:
        raise Deny("not_found")
    args = {"b": _business(uow), "m": marketplace, "s": first, "e": after}
    ranked = uow.tx.execute(text(
        f"select {_LINE_COLUMNS}, row_number() over (partition by l.sub_order, l.transaction_id"
        "  order by f.created_at desc, f.id desc) as rank"
        " from imports.payout_lines l join imports.payout_files f on f.id = l.file_id and f.business_id = l.business_id"
        " where l.business_id = :b and l.marketplace = :m and f.status = 'read' and l.hold is null"
        " and l.payment_date >= :s and l.payment_date < :e"), args).all()
    current = [PayoutLine(*r[:-1]) for r in ranked if r[-1] == 1]
    current.sort(key=lambda ln: (ln.payment_date, ln.sub_order, ln.transaction_id), reverse=True)
    held = [PayoutLine(*r) for r in uow.tx.execute(text(
        f"select {_LINE_COLUMNS} from imports.payout_lines l join imports.payout_files f on f.id = l.file_id"
        " and f.business_id = l.business_id where l.business_id = :b and l.marketplace = :m and f.status = 'read'"
        " and l.hold is not null and (l.payment_date is null and f.period_from < :e and f.period_to >= :s"
        " or l.payment_date >= :s and l.payment_date < :e) order by f.created_at desc, l.row_number"), args).all()]
    totals = {h: sum((getattr(ln, h) or Decimal() for ln in current), Decimal()) for h in HEADS}
    return Month(month=month_text, marketplace=marketplace, totals=totals,
                 transactions=len({ln.transaction_id for ln in current}), lines=current,
                 replaced=len(ranked) - len(current), held=held)
