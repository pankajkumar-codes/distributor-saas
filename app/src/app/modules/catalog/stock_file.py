"""The stock list a business downloads (#989, D-232): the products the Products page shows, with what is in stock, for
a company's super stockist. Excel straight away; a PDF through the renderer Lambda (template `stock-statement`,
renderer/renderer/stock_template.py), asynchronous like the invoice PDF.

Both files have the business's logo (while the logo switch is on), its name, address and GSTIN at the top, when the
list was made (India time), and what it was narrowed to (company, search, archived). Then one row per product: code,
name, company, HSN, unit, MRP and the quantity in stock. No purchase price and no selling rate: the file goes to
someone outside the business. Products at zero (or below zero) are included, so the reader sees what ran out.

The quantity is what Kartaa recorded since stock was turned on (#800): purchase bills confirmed as goods to sell,
Kartaa invoices and notes, opening stock and adjustments. Marketplace sales and invoices made outside Kartaa are not in
it, and both files say so. While stock is off there is nothing to give: 409 stock_off.

A list longer than MAX_ROWS is refused (409 stock_file_too_big) rather than cut short: a stock statement that quietly
leaves products out would mislead. Every cell is a value, never a formula (text starting with =, +, - or @ stays
text).
"""

import base64
import binascii
import json
from fractions import Fraction
import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from io import BytesIO

from openpyxl import Workbook
from openpyxl.drawing.image import Image
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from app.modules.business.interface import get_profile, logo_for_file, stock_since
from app.modules.identity.interface import member_role
from app.modules.refdata import state_name
from platform_common import jobs, render
from platform_common.clock import IST, get_clock
from platform_common.errors import Conflict, Deny
from platform_common.ids import uuid7
from platform_common.permissions import Permission, has_permission
from platform_common.storage import get_store
from platform_common.uow import UnitOfWork

from . import products

JOB = "catalog.stock_file_pdf"
TICKED_MAX = 100  # ticked products one file may list: a page of the list holds at most 100
_UUID_BYTES = 16
MAX_ROWS = 1000  # products one file may list; the renderer's stock template takes the same (a 1000-line invoice renders in
# about 12 s, well inside the renderer's 60 s)
COLUMNS = ("Code", "Product", "Company", "HSN", "Unit", "MRP (₹)", "In stock")
NOT_COUNTED = ("Stock as recorded in Kartaa: purchase bills confirmed as goods to sell, Kartaa invoices and notes,"
               " opening stock and adjustments. Sales on Amazon, Flipkart and Meesho and invoices made outside Kartaa"
               " are not counted.")
_NOT_IN_A_FILE_NAME = '<>:"/\\|?*'


@dataclass(frozen=True)
class Filters:
    """What the Products page was narrowed to; the same meaning as its list's parameters."""

    q: str | None = None
    status: str = "active"
    company: str | None = None
    sort: str | None = None
    ids: tuple[uuid.UUID, ...] | None = None  # the ticked products (#989); then the other filters don't narrow

    def encode(self) -> str:
        # The ids go as 16 bytes each, so 100 of them fit the job's natural key (a unique index) comfortably.
        # Ticked products ignore the search and the company, so those are left out then.
        if self.ids:
            d = {"o": self.sort, "i": base64.urlsafe_b64encode(b"".join(i.bytes for i in self.ids)).decode()}
        else:
            d = {"q": self.q, "s": self.status, "c": self.company, "o": self.sort}
        return json.dumps(d, separators=(",", ":"), ensure_ascii=False)

    @staticmethod
    def decode(value: str) -> "Filters":
        try:
            d = json.loads(value)
            raw = base64.urlsafe_b64decode(d["i"]) if d.get("i") else b""
            ids = tuple(uuid.UUID(bytes=raw[n:n + _UUID_BYTES]) for n in range(0, len(raw), _UUID_BYTES)) or None
        except (ValueError, TypeError, binascii.Error) as exc:
            raise jobs.JobFailed("not_found") from exc
        return Filters(q=d.get("q"), status=d.get("s") or "active", company=d.get("c"), sort=d.get("o"), ids=ids)


@dataclass(frozen=True)
class Header:
    name: str
    address: list[str]
    gstin: str | None
    made_at: str  # "01 Jan 2027, 06:42 PM IST"
    narrowed: str  # "Company: Molecule", "All products", ...
    logo: tuple[str, bytes, int, int] | None  # content type, bytes, width, height


def _check_on(uow: UnitOfWork) -> None:
    if stock_since(uow.tx) is None:
        raise Conflict("stock_off", "Stock is off, so there is no stock to download",
                       fix="Turn on Stock in Settings, enter the quantities you hold, then download again")


def _narrowed(f: Filters) -> str:
    if f.ids:
        return f"{len(f.ids)} ticked product{'' if len(f.ids) == 1 else 's'}"
    parts = []
    if f.company == products.NO_COMPANY:
        parts.append("Products with no company")
    elif f.company and f.company.strip():
        parts.append(f"Company: {f.company.strip()}")
    if f.q and f.q.strip():
        parts.append(f"Search: {f.q.strip()}")
    if f.status == "archived":
        parts.append("Archived products")
    elif f.status == "all":
        parts.append("Active and archived products")
    return "; ".join(parts) or "All products"


def _header(uow: UnitOfWork, f: Filters, now: datetime) -> Header:
    tx = uow.tx
    today = now.astimezone(IST).date()
    p = get_profile(tx)
    name = ((p.trade_name or p.legal_name) if p else None) or "Your business"
    address = []
    if p:
        address = [x for x in (p.address_line1, p.address_line2) if x]
        town = " ".join(x for x in (p.city, p.pin) if x)
        state = state_name(tx, p.address_state_code or p.state_code, today) if (p.address_state_code or p.state_code) else None
        address += [x for x in (town, state) if x]
    return Header(name=name, address=address, gstin=p.gstin if p else None,
                  made_at=f"{now.astimezone(IST):%d %b %Y, %I:%M %p} IST", narrowed=_narrowed(f),
                  logo=logo_for_file(tx, today))


def quantity(value: Decimal) -> str:
    """12.000 as "12", 2.500 as "2.5": the quantity as the business counts it, never rounded."""
    text_ = f"{value:.3f}".rstrip("0").rstrip(".")
    return "0" if text_ in ("-0", "") else text_


def rows(uow: UnitOfWork, f: Filters, now: datetime) -> list[tuple[str, str, str, str, str, Decimal | None, Decimal]]:
    """One row per product the filters pick, in the list's order; 409 while stock is off or past MAX_ROWS."""
    _check_on(uow)
    if f.ids:  # the ticked products, whatever else the list was narrowed to; all of them this business's, or 404
        items, more = products.search(uow, q=None, status="all", filter_=None, on=now.astimezone(IST).date(),
                                      limit=MAX_ROWS, offset=0, sort=f.sort, ids=list(f.ids))
        if len(items) != len(set(f.ids)):
            raise Deny("not_found")
    else:
        items, more = products.search(uow, q=f.q, status=f.status, filter_=None, on=now.astimezone(IST).date(),
                                      limit=MAX_ROWS, offset=0, sort=f.sort, company=f.company)
    if more:
        raise Conflict("stock_file_too_big", f"The list has more than {MAX_ROWS:,} products, too many for one file",
                       fix="Pick a company or search to narrow the list, then download again")
    return [(p.code, p.name, p.company or "", p.hsn or "", p.uqc, p.mrp, held or Decimal()) for p, _, held in items]


def file_name(f: Filters, now: datetime, ext: str) -> str:
    """"Stock Molecule <day> <hour-minute>.xlsx": the company when one is picked, then the day and time (India), so two
    downloads never share a name (#980)."""
    company = "" if f.ids or f.company in (None, products.NO_COMPANY) else f.company
    spaced = "".join(" " if c in _NOT_IN_A_FILE_NAME or c.isspace() else c for c in company)
    name = " ".join("".join(c for c in spaced if c.isprintable()).split())[:60].strip(" .")
    return " ".join(x for x in ("Stock", name, f"{now.astimezone(IST):%Y-%m-%d %H-%M}") if x) + f".{ext}"


# --- Excel -------------------------------------------------------------------------------------------------------


class _Picture(Image):
    """An image openpyxl writes from bytes whose size we already know, so it needs no imaging library (the app's
    bundle carries none)."""

    def __init__(self, data: bytes, fmt: str, width: int, height: int):  # noqa: D107 (no super(): it would need Pillow)
        self.ref = None
        self._bytes = data
        self.format = fmt
        self.width, self.height = width, height

    def _data(self) -> bytes:
        return self._bytes


def _text(ws, row: int, col: int, value: str, **style):
    c = ws.cell(row=row, column=col, value=value)
    c.data_type = "s"  # never a formula, whatever the text starts with
    for k, v in style.items():
        setattr(c, k, v)
    return c


def xlsx(header: Header, lines: list) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Stock"
    col = 1
    if header.logo is not None:
        content_type, data, w, h = header.logo
        scale = min(Fraction(1), Fraction(64, max(h, 1)), Fraction(160, max(w, 1)))  # about 17 mm tall at most, like the invoice's
        ws.add_image(_Picture(data, "png" if content_type == "image/png" else "jpeg", round(w * scale), round(h * scale)), "A1")
        col = 3
    top = [(header.name, Font(bold=True, size=14))] + [(x, None) for x in header.address]
    if header.gstin:
        top.append((f"GSTIN: {header.gstin}", None))
    for i, (value, font) in enumerate(top, 1):
        c = _text(ws, i, col, value)
        if font:
            c.font = font
    r = max(len(top), 4 if header.logo else 0) + 2
    _text(ws, r, 1, "Stock statement", font=Font(bold=True, size=12))
    _text(ws, r + 1, 1, f"Made on {header.made_at}. {header.narrowed}.")
    _text(ws, r + 2, 1, NOT_COUNTED)
    r += 4
    for i, title in enumerate(COLUMNS, 1):
        _text(ws, r, i, title, font=Font(bold=True), alignment=Alignment(horizontal="right" if i >= 6 else "left"))
    for line in lines:
        r += 1
        code, name, company, hsn, unit, mrp, held = line
        for i, value in enumerate((code, name, company, hsn, unit), 1):
            _text(ws, r, i, value)
        if mrp is not None:
            ws.cell(row=r, column=6, value=mrp).number_format = "#,##0.00"
        ws.cell(row=r, column=7, value=held).number_format = "#,##0.###"
    if not lines:
        _text(ws, r + 1, 1, "No products match.")
    for i, width in enumerate((14, 40, 20, 10, 7, 11, 11), 1):
        ws.column_dimensions[get_column_letter(i)].width = width
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def excel(uow: UnitOfWork, f: Filters, now: datetime) -> tuple[bytes, str]:
    lines = rows(uow, f, now)
    return xlsx(_header(uow, f, now), lines), file_name(f, now, "xlsx")


# --- PDF ---------------------------------------------------------------------------------------------------------


def render_input(header: Header, lines: list) -> dict:
    doc = {
        "v": 1, "template": "stock-statement",
        "seller": {"name": header.name, "lines": header.address, "gstin": header.gstin},
        "title": "Stock statement", "subtitle": [f"Made on {header.made_at}", header.narrowed],
        "columns": list(COLUMNS),
        "rows": [[code, name, company, hsn, unit, "" if mrp is None else f"{mrp:,.2f}", quantity(held)]
                 for code, name, company, hsn, unit, mrp, held in lines],
        "notes": [NOT_COUNTED],
    }
    if header.logo is not None:
        doc["logo"] = {"type": header.logo[0], "data": base64.b64encode(header.logo[1]).decode()}
    return doc


def start_pdf(uow: UnitOfWork, f: Filters) -> uuid.UUID:
    """Queue one PDF of the list as it is now. Stock off is refused here too, so the user hears it straight away."""
    _check_on(uow)
    if f.ids:  # every ticked product this business's, or the same 404 now rather than a failed PDF later
        found, _ = products.search(uow, q=None, status="all", filter_=None, on=get_clock().today(), limit=MAX_ROWS,
                                   offset=0, ids=list(f.ids))
        if len(found) != len(set(f.ids)):
            raise Deny("not_found")
    return jobs.create(uow, JOB, natural_key=f"{uuid7()}:{f.encode()}")


def pdf_status(uow: UnitOfWork, job_id: uuid.UUID) -> dict:
    """queued, rendering, ready (a 60-second link) or failed. A job that is not a stock PDF is the same 404 as one that
    does not exist; row-level security hides every other business's."""
    job = jobs.get(uow, job_id)
    if job is None or job.type != JOB:
        raise Deny("not_found")
    if job.status == "failed":
        return {"status": "failed", "error_code": job.error_code}
    if job.status != "done":
        return {"status": "queued"}
    business = uow.principal.business_id
    if not render.is_rendered(business, job_id):
        if render.has_failed(business, job_id) or get_clock().now() - job.updated_at > render.GIVE_UP_AFTER:
            return {"status": "failed", "error_code": "render_failed"}
        return {"status": "rendering"}
    name = (job.result or {}).get("file_name") or "Stock.pdf"
    return {"status": "ready", "url": get_store().presign_get(business, render.document_key(business, job_id), download_name=name)}


@jobs.handler(JOB)
def run(ctx: jobs.JobContext) -> dict:
    uow = ctx.uow
    p = uow.principal
    if not has_permission(member_role(uow.tx, p.business_id, p.user_id), Permission.CATALOG_VIEW):
        raise jobs.JobFailed("not_allowed")
    view = jobs.get(uow, ctx.job_id)
    if view is None or not view.natural_key or ":" not in view.natural_key:
        raise jobs.JobFailed("not_found")
    f = Filters.decode(view.natural_key.split(":", 1)[1])
    now = get_clock().now()
    try:
        lines = rows(uow, f, now)
    except Conflict as exc:
        raise jobs.JobFailed(exc.code) from None
    except Deny:  # a ticked product deleted since the press
        raise jobs.JobFailed("not_found") from None
    render.request(p.business_id, ctx.job_id, render_input(_header(uow, f, now), lines))
    return {"render_id": str(ctx.job_id), "file_name": file_name(f, now, "pdf")}

