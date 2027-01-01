"""Finalized-invoice PDFs (R2-M5): the same job-and-renderer path as the draft preview.

    POST /b/{b}/documents/{id}/pdf          -> 202 {job_id, attempt}
    GET  /b/{b}/documents/{id}/pdf/{job_id} -> {status, url?}

A finalized document never changes (sales.documents is insert-only), so its PDF is made from
the stored rows and the print snapshot taken at finalize (finalize._print), never from the
live profile, customer or product. Asking again gives the same job and the same PDF. Only if
the last attempt failed does a new request make a new attempt: the job's natural key is
`<document id>:<attempt>`, and the earlier failed jobs stay as the record.

A practice document's page says so in its title, a box and a watermark; a live one (#477, D-121) is titled tax
invoice, credit note or debit note (renderer/document_template.py). The PDF is
made on request, not queued by finalize, so a finalize never waits on the renderer.
A cancelled invoice's PDF says CANCELLED with the date and reason (#468). Cancelling is the one thing that changes
what the PDF shows, so a PDF made before the cancel is not handed back after it: the next request is a new attempt.
Every value is a decimal string formatted here. The only sums are a line's own total (its stored
taxable value plus its stored tax amounts) and the tax summary by HSN and rate (#450), which adds
up the stored line amounts, so it always equals the stored invoice totals.
"""

import base64
import re
import uuid
from urllib.parse import quote, urlencode
from datetime import date
from decimal import Decimal

import segno
from sqlalchemy import text

from app.modules.business.interface import logo_image, signature_image
from app.modules.identity.interface import member_role
from app.modules.refdata import state_name
from platform_common import audit, jobs, render
from platform_common.clock import IST, get_clock
from platform_common.errors import Deny
from platform_common.permissions import Permission, has_permission
from platform_common.storage import get_store
from platform_common.uow import UnitOfWork

from . import bank_accounts
from .cancel import cancellation

JOB = "sales.document_pdf"
_GSTIN_PAN = re.compile(r"[0-9]{2}([A-Z]{5}[0-9]{4}[A-Z])[0-9A-Z]{3}")


# A file name can't hold these on Windows; Android and iPhones refuse some of them too.
_NOT_IN_A_FILE_NAME = '<>:"/\\|?*'
_BUYER_CHARS = 60  # with the number in front this stays under the 255 bytes a file name may have, in any script


def file_name(doc_number: str, buyer: str | None, practice: bool = False) -> str:
    """The name the PDF is saved and shared under (#978): the number, then the buyer, "INV-26-12-000003 Sharma
    Traders.pdf". A practice document says so first. Without a buyer's name the number stands alone; it is unique by itself."""
    number = re.sub(r"[^A-Za-z0-9]+", "-", doc_number).strip("-") or "invoice"
    spaced = "".join(" " if c in _NOT_IN_A_FILE_NAME or c.isspace() else c for c in buyer or "")
    name = " ".join("".join(c for c in spaced if c.isprintable()).split())[:_BUYER_CHARS].strip(" .")
    return " ".join(p for p in ("Practice" if practice else "", number, name) if p) + ".pdf"


def _exists(uow: UnitOfWork, document_id: uuid.UUID) -> None:
    found = uow.tx.execute(
        text("select 1 from sales.documents where id = :d and business_id = :b"),
        {"d": document_id, "b": uow.principal.business_id},
    ).first()
    if found is None:
        raise Deny("not_found")


def _failed(uow: UnitOfWork, job: jobs.JobView) -> str | None:
    """The error code if this attempt has failed, else None."""
    if job.status == "failed":
        return job.error_code
    if job.status != "done":
        return None
    business = uow.principal.business_id
    if render.is_rendered(business, job.id):
        return None
    if render.has_failed(business, job.id) or get_clock().now() - job.updated_at > render.GIVE_UP_AFTER:
        return "render_failed"
    return None


def _attempt(job: jobs.JobView) -> int:
    *_, number = (job.natural_key or "").rpartition(":")
    return int(number)


def queue(uow: UnitOfWork, document_id: uuid.UUID) -> tuple[uuid.UUID, int]:
    """The job for this document's PDF: (job id, attempt). A new attempt only after the last one failed."""
    _exists(uow, document_id)
    last = jobs.latest(uow, JOB, f"{document_id}:")
    cancel = cancellation(uow.tx, uow.principal.business_id, document_id)
    stale = last is not None and cancel is not None and last.created_at < cancel.cancelled_at
    attempt = 1 if last is None else _attempt(last) + (1 if stale or _failed(uow, last) else 0)
    job_id = jobs.create(uow, JOB, natural_key=f"{document_id}:{attempt}")
    if last is None or attempt != _attempt(last):
        audit.record(uow, "document.pdf_requested", "document", document_id, data={"attempt": attempt})
    return job_id, attempt


def status(uow: UnitOfWork, document_id: uuid.UUID, job_id: uuid.UUID) -> dict:
    """queued, rendering, ready (with a 60-second link) or failed. A job that is not this
    document's PDF is the same 404 as one that doesn't exist."""
    job = jobs.get(uow, job_id)
    if job is None or job.type != JOB or not (job.natural_key or "").startswith(f"{document_id}:"):
        raise Deny("not_found")
    code = _failed(uow, job)
    if code is not None:
        return {"status": "failed", "error_code": code}
    if job.status != "done":
        return {"status": "queued"}
    business = uow.principal.business_id
    if not render.is_rendered(business, job_id):
        return {"status": "rendering"}
    row = uow.tx.execute(
        text("select doc_number, counterparty_name, is_practice from sales.documents where id = :d and business_id = :b"),
        {"d": document_id, "b": business},
    ).one()
    name = file_name(row.doc_number, row.counterparty_name, row.is_practice)
    url = get_store().presign_get(business, render.document_key(business, job_id), download_name=name)
    return {"status": "ready", "url": url, "name": name}


def current(uow: UnitOfWork, document_id: uuid.UUID) -> dict:
    """Where the PDF stands, without asking for one: `none` before any request, else the newest attempt's status
    (queued, rendering, ready with a link, failed) and its job id, so a reload can pick the poll up again."""
    last = jobs.latest(uow, JOB, f"{document_id}:")
    if last is None:
        return {"status": "none", "job_id": None, "attempt": None}
    return {**status(uow, document_id, last.id), "job_id": str(last.id), "attempt": _attempt(last)}


# -- the job ------------------------------------------------------------------------------

DASH = "—"


def _money(value) -> str | None:
    return None if value is None else str(Decimal(value).quantize(Decimal("0.01")))


def signed_money(value) -> str | None:
    """The Round off amount with its sign, +0.50 or -0.49 (#782); nothing when the total was not changed."""
    return f"{Decimal(value).quantize(Decimal('0.01')):+f}" if value else None


def _qty(value) -> str:
    return format(Decimal(value).normalize(), "f")


def _state(tx, code: str | None, on: date) -> str | None:
    if not code:
        return None
    name = state_name(tx, code, on)
    return f"{name} ({code})" if name else code


def _address(*parts) -> list[str]:
    return [p for p in parts if p]


def _ship_to(tx, snap: dict, on: date) -> dict | None:
    """The ship-to for the page: its address and state, and a name (#452): the consignee named on the invoice, else the
    bill-to's name, because without a consignee the goods go to the buyer's own delivery address."""
    ship = _party(tx, snap.get("ship_to"), on)
    if ship is None:
        return None
    bill = snap.get("bill_to") or snap.get("cash_buyer") or {}
    return {"name": ship["name"] or bill.get("name") or bill.get("legal_name"), "address": ship["address"],
            "state": ship["state"]}


def _party(tx, p: dict | None, on: date) -> dict | None:
    if p is None:
        return None
    return {
        "name": p.get("name") or p.get("legal_name"),
        "gstin": p.get("gstin"),
        "address": _address(p.get("line1"), p.get("line2"), " ".join(_address(p.get("city"), p.get("pin"))) or None),
        "state": _state(tx, p.get("state_code"), on),
    }


def _lines(tx, business_id: uuid.UUID, document_id: uuid.UUID) -> list[dict]:
    """The stored lines with their stored tax amounts, as decimal strings; the only sum is a line's own total."""
    lines = []
    for ln in tx.execute(
        text("select id, line_no, name, hsn, uqc, quantity, unit_price, gross, line_discount, taxable, rate, mrp,"
             " discount_percent from sales.document_lines where document_id = :d and business_id = :b order by line_no"),
        {"d": document_id, "b": business_id},
    ).mappings().all():
        taxes = tx.execute(
            text("select component, rate, amount from sales.document_line_taxes where line_id = :l and"
                 " business_id = :b order by component"),
            {"l": ln["id"], "b": business_id},
        ).all()
        lines.append({
            # A note line (#466) has no unit price, and one made by amount no quantity: the page shows a dash.
            "no": str(ln["line_no"]), "description": ln["name"], "hsn": ln["hsn"],
            "quantity": DASH if ln["quantity"] is None else _qty(ln["quantity"]),
            "uqc": None if ln["quantity"] is None else ln["uqc"], "mrp": _money(ln["mrp"]),
            "unit_price": DASH if ln["unit_price"] is None else _money(ln["unit_price"]),
            "gross": _money(ln["gross"]),
            "discount": _money(ln["line_discount"]) if ln["line_discount"] else None,
            "discount_percent": _qty(ln["discount_percent"])
            if ln["line_discount"] and ln["discount_percent"] is not None else None,
            "taxable": _money(ln["taxable"]),
            "taxes": [{"component": c, "rate": _qty(r), "amount": _money(a)} for c, r, a in taxes],
            "total": _money(Decimal(ln["taxable"]) + sum((Decimal(a) for _, _, a in taxes), Decimal())),
            "_rate": ln["rate"],  # for hsn_summary only; dropped before the render input is written
        })
    return lines


def _without_rate(lines: list[dict]) -> list[dict]:
    return [{k: v for k, v in ln.items() if k != "_rate"} for ln in lines]


def hsn_summary(lines: list[dict]) -> list[dict]:
    """The stored lines added up by (HSN, GST rate), in first-seen order: taxable value and each tax component.
    Sums of stored amounts only, so the rows always add up to the invoice's stored totals (#450)."""
    groups: dict[tuple[str, Decimal], dict] = {}
    for ln in lines:
        g = groups.setdefault((ln["hsn"], Decimal(ln["_rate"])), {"taxable": Decimal(), "taxes": {}})
        g["taxable"] += Decimal(ln["taxable"])
        for t in ln["taxes"]:
            g["taxes"][t["component"]] = g["taxes"].get(t["component"], Decimal()) + Decimal(t["amount"])
    return [
        {"hsn": hsn, "rate": _qty(rate), "taxable": _money(g["taxable"]),
         "taxes": [{"component": c, "amount": _money(a)} for c, a in g["taxes"].items()]}
        for (hsn, rate), g in groups.items()
    ]


def pan_of(gstin: str | None) -> str | None:
    """The PAN inside a GSTIN (the ten characters after the state code), when it has the PAN shape; else None."""
    found = _GSTIN_PAN.fullmatch(gstin or "")
    return found.group(1) if found else None


def _pos_basis(tx, business_id: uuid.UUID, document_id: uuid.UUID, counterparty_gstin: str | None,
               snap: dict) -> tuple[str, str | None]:
    """Why the stored place of supply is what it is, read back from what finalize stored: the override trail, whether
    the buyer had a GSTIN, and the third-party and customer-collects flags in the print snapshot. The same order as
    `compute.core._place_of_supply`; it states what the app did and adds no rule of its own."""
    reason = tx.execute(
        text("select reason from sales.pos_overrides where document_id = :d and business_id = :b"),
        {"d": document_id, "b": business_id},
    ).scalar_one_or_none()
    if reason is not None:
        return "override", reason
    if not counterparty_gstin:
        return "buyer_address", None
    if snap.get("ship_to_third_party"):
        return "third_party", None
    if snap.get("customer_collects"):
        return "customer_collects", None
    return "delivery", None


def view(tx, business_id: uuid.UUID, document_id: uuid.UUID) -> dict:
    """What the invoice page shows besides the stored header: the buyer and ship-to as snapshotted at finalize, the
    place of supply, the lines with their tax split, and the amount in words. Read-only; no money is worked out."""
    doc = tx.execute(
        text("select print, doc_date, pos_state_code, counterparty_gstin, amount_in_words, gross_total,"
             " line_discount_total, invoice_discount, charges_total, cess_total"
             " from sales.documents where id = :d and business_id = :b"),
        {"d": document_id, "b": business_id},
    ).mappings().one()
    snap, on = doc["print"], doc["doc_date"]
    basis, override_reason = _pos_basis(tx, business_id, document_id, doc["counterparty_gstin"], snap)
    buyer = _party(tx, snap.get("bill_to"), on)
    if buyer is None and snap.get("cash_buyer"):
        buyer = _party(tx, snap["cash_buyer"], on)
    ship = _ship_to(tx, snap, on)
    labels = snap.get("charge_labels") or []
    return {
        "buyer": buyer,
        "ship_to": None if ship is None else {"address": ship["address"], "state": ship["state"]},
        "place_of_supply": _state(tx, doc["pos_state_code"], on),
        "pos_basis": basis,
        "pos_override_reason": override_reason,
        "lines": _without_rate(_lines(tx, business_id, document_id)),
        "gross_total": _money(doc["gross_total"]),
        "line_discount_total": _money(doc["line_discount_total"]),
        "invoice_discount": _money(doc["invoice_discount"]),
        "charges_total": _money(doc["charges_total"]),
        "charges_label": ", ".join(labels) or ("Charges" if doc["charges_total"] else None),
        "cess_total": _money(doc["cess_total"]),
        "amount_in_words": doc["amount_in_words"],
        "original": snap.get("original"),
        "reason": snap.get("reason"),
        "stock_treatment": snap.get("stock_treatment"),
    }


def build(tx, business_id: uuid.UUID, document_id: uuid.UUID) -> dict:
    """The render input for one stored document (template invoice-document)."""
    doc = tx.execute(
        text("select doc_number as number, kind, doc_date, due_date, is_practice, print, pos_state_code, taxable_total,"
             " cgst_total, sgst_total, utgst, igst_total, round_off, doc_total, amount_in_words, is_inter_state,"
             " invoice_discount, charges_total from sales.documents where id = :d and business_id = :b"),
        {"d": document_id, "b": business_id},
    ).mappings().one_or_none()
    if doc is None:
        raise jobs.JobFailed("document_not_found")
    on, snap = doc["doc_date"], doc["print"]
    lines = _lines(tx, business_id, document_id)
    if doc["is_inter_state"]:
        heads = [("IGST", doc["igst_total"])]
    else:
        heads = [("CGST", doc["cgst_total"]), ("UTGST" if doc["utgst"] else "SGST", doc["sgst_total"])]
    labels = snap.get("charge_labels") or []
    seller = snap.get("seller") or {}
    ship = _ship_to(tx, snap, on)
    seller_out = _party(tx, seller, on) or {}
    trade = seller.get("trade_name")
    seller_out["trade_name"] = trade if trade and trade != seller.get("legal_name") else None
    seller_out["pan"] = pan_of(seller_out.get("gstin"))
    note = None
    # CGST Rule 48(1): goods invoices in triplicate. One PDF holds the three copies, each its own page set (#454).
    # The transporter's is last (#776, D-172), so a seller who doesn't need it prints the first pages. The words stay: the
    # rule makes the duplicate the transporter's and the triplicate the supplier's.
    copies = ["Original for Recipient", "Triplicate for Supplier", "Duplicate for Transporter"]
    if doc["kind"] in ("credit_note", "debit_note"):
        # Rule 53(1A) (#456): the note names the invoice it adjusts; an original and a duplicate, no transporter copy.
        original = snap.get("original") or {}
        note = {"kind": doc["kind"], "original_number": original.get("number"),
                "original_date": original.get("date"), "reason": snap.get("reason")}
        copies = ["Original for Recipient", "Duplicate for Supplier"]
    cancel = cancellation(tx, business_id, document_id)
    upi = upi_block(snap.get("upi"), doc["number"], doc["doc_total"]) if note is None and cancel is None else None
    banks = bank_accounts.print_block(snap.get("banks")) if note is None and cancel is None else []
    out = {
        "template": "invoice-document",
        "practice": doc["is_practice"],
        "note": note,
        "cancelled": None if cancel is None else {
            "date": cancel.cancelled_at.astimezone(IST).date().isoformat(), "reason": cancel.reason_label},
        "number": doc["number"],
        "doc_date": on.isoformat(),
        "due_date": doc["due_date"].isoformat() if doc["due_date"] and note is None else None,
        "copy_label": "Original for Recipient",
        "copies": copies,
        "seller": seller_out,
        "buyer": _party(tx, snap.get("bill_to"), on),
        "ship_to": ship,
        "place_of_supply": _state(tx, doc["pos_state_code"], on),
        "reverse_charge": "No",
        "lines": _without_rate(lines),
        "hsn_summary": hsn_summary(lines),
        "charges": [{"label": ", ".join(labels) or "Charges", "amount": _money(doc["charges_total"])}]
        if doc["charges_total"] else [],
        "invoice_discount": _money(doc["invoice_discount"]) if doc["invoice_discount"] else None,
        **({"upi": upi} if upi else {}),
        **({"banks": banks} if banks else {}),
        "totals": {
            "taxable": _money(doc["taxable_total"]),
            "taxes": [{"component": c, "amount": _money(a)} for c, a in heads],
            "round_off": signed_money(doc["round_off"]),
            "total": _money(doc["doc_total"]),
            "in_words": doc["amount_in_words"],
        },
    }
    signature = _signature(tx, business_id, snap)
    if signature is not None:  # #601: with none the key is left out, so the render input is exactly as before
        out["signature"] = signature
    logo = _logo(tx, business_id, snap)
    if logo is not None:  # #613: likewise, with none the key is left out
        out["logo"] = logo
    return out


def _logo(tx, business_id: uuid.UUID, snap: dict) -> dict | None:
    """The logo the document was finalized with (#613), as the renderer takes it, or None. Like `_signature`."""
    logo_id = snap.get("logo_id")
    if not logo_id:
        return None
    found = logo_image(tx, business_id, logo_id)
    if found is None:  # cannot happen under the insert-only table; print no logo rather than fail the PDF
        return None
    content_type, image = found
    return {"type": content_type, "data": base64.b64encode(image).decode()}


def _signature(tx, business_id: uuid.UUID, snap: dict) -> dict | None:
    """The signature picture the document was finalized with (#601), as the renderer takes it, or None. The snapshot
    names the business's signature row; the row is insert-only, so the PDF always shows what was issued."""
    signature_id = snap.get("signature_id")
    if not signature_id:
        return None
    found = signature_image(tx, business_id, signature_id)
    if found is None:  # cannot happen under the insert-only table; print the blank space rather than fail the PDF
        return None
    content_type, image = found
    return {"type": content_type, "data": base64.b64encode(image).decode()}


def upi_link(upi_id: str, name: str, amount: str, number: str) -> str:
    """The UPI deep link a payment app reads (NPCI UPI linking spec): payee, name, amount, rupees, the invoice number."""
    q = {"pa": upi_id, "pn": name, "am": amount, "cu": "INR", "tn": number}
    return "upi://pay?" + urlencode(q, quote_via=quote, safe="@/")


def upi_block(upi: dict | None, number: str, total) -> dict | None:
    """The QR block on an invoice PDF (#599 U-3), from the UPI details finalize copied onto the invoice: the link as a
    QR matrix of "0"/"1" rows the renderer draws as boxes. None when the invoice carries no UPI details."""
    if not upi or not upi.get("id"):
        return None
    amount = _money(total)
    link = upi_link(upi["id"], upi.get("name") or "", amount, number)
    qr = segno.make(link, error="m", micro=False)
    rows = ["".join("1" if cell else "0" for cell in row) for row in qr.matrix]
    return {"id": upi["id"], "name": upi.get("name") or "", "amount": amount, "reference": number, "qr": rows}


@jobs.handler(JOB)
def run(ctx: jobs.JobContext) -> dict:
    view = jobs.get(ctx.uow, ctx.job_id)
    if view is None or not view.natural_key:
        raise jobs.JobFailed("not_found")
    document_id = uuid.UUID(view.natural_key.partition(":")[0])
    p = ctx.uow.principal
    # The job runs as whoever asked, a moment later; they may have lost access since.
    if not has_permission(member_role(ctx.uow.tx, p.business_id, p.user_id), Permission.DOCUMENTS_VIEW):
        raise jobs.JobFailed("not_allowed")
    render.request(p.business_id, ctx.job_id, build(ctx.uow.tx, p.business_id, document_id))
    return {"render_id": str(ctx.job_id)}
