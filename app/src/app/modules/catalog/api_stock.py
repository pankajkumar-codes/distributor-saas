"""Stock routes (R2-M3) under /api/v1/b/{business_id}, on business_uow.

The stock list, one product's stock line, its movements, opening stock (#797), a count correction (adjustment)
and a reversal.
Quantities travel as decimal strings with 3 decimals; dates as YYYY-MM-DD. POSTs take an
Idempotency-Key. Business type never gates a stock route (D-095). Setting the selling price per 1 qty is the existing
PATCH /products/{id} (sale_rate, If-Match). Nothing here ever blocks a sale: "no stock" is
information, not a refusal.
"""

import uuid
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi import status as http
from pydantic import BaseModel, ConfigDict, Field

from platform_common.clock import Clock, get_clock
from platform_common.idempotency import run_once
from platform_common.paging import PageParams, page_params
from platform_common.permissions import Permission, require
from platform_common.storage import get_store, key_for
from platform_common.uow import BusinessUoW, parse_id

from . import inventory, products, stock_file

router = APIRouter(tags=["stock"])
VIEW = [Depends(require(Permission.CATALOG_VIEW))]
EDIT = [Depends(require(Permission.CATALOG_EDIT))]


class StockItemOut(BaseModel):
    product_id: str
    code: str
    name: str
    uqc: str
    status: str
    sale_rate: str  # per 1 qty, excluding GST
    price_needed: bool
    on_hand: str | None  # 3 decimals; may be negative. None while stock is off (#800)
    no_stock: bool  # on hand is zero or less; a sale is still allowed. False while stock is off
    has_opening: bool  # opening stock is entered; once per product each time stock is turned on (#797, #800)


class StockPageOut(BaseModel):
    items: list[StockItemOut]
    has_more: bool


class MovementOut(BaseModel):
    id: str
    product_id: str
    kind: Literal["purchase_in", "sale_out", "adjustment", "reversal", "return_in", "written_off", "opening"]
    quantity: str  # signed, 3 decimals
    occurred_on: date
    source_type: Literal["purchase_invoice", "sales_invoice", "sales_credit_note", "credit_note_write_off",
                         "sales_debit_note"] | None
    source_id: str | None
    source_line_id: str | None
    unit_cost: str | None
    is_practice: bool  # a sale_out from a practice-numbered invoice
    reverses_id: str | None
    reversed_by_id: str | None
    reason: str | None
    created_at: str
    created_by: str
    is_opening: bool  # opening stock (#797), including a later period's opening stored as an adjustment (#800); never undone


class MovementPageOut(BaseModel):
    items: list[MovementOut]
    has_more: bool


class AdjustmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quantity: Annotated[str, Field(max_length=24)]  # signed decimal string, not zero
    reason: Annotated[str, Field(max_length=300)]
    occurred_on: date


class OpeningIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quantity: Annotated[str, Field(max_length=24)]  # more than zero, at most 3 decimals
    occurred_on: date  # the day the business held this stock
    unit_cost: Annotated[str | None, Field(max_length=24)] = None  # per 1 qty, excluding GST; stored only


class ReversalIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: Annotated[str, Field(max_length=300)]


def _qty(value) -> str:
    return f"{value:.3f}"


def _item(r: inventory.StockRow) -> dict:
    return {"product_id": str(r.product_id), "code": r.code, "name": r.name, "uqc": r.uqc, "status": r.status,
            "sale_rate": f"{r.sale_rate:.2f}", "price_needed": r.price_needed,
            "on_hand": None if r.on_hand is None else _qty(r.on_hand),
            "no_stock": r.no_stock, "has_opening": r.has_opening}


def _movement(m: inventory.Movement) -> dict:
    def s(v):
        return None if v is None else str(v)

    return {"id": str(m.id), "product_id": str(m.product_id), "kind": m.kind, "quantity": _qty(m.quantity),
            "occurred_on": m.occurred_on, "source_type": m.source_type, "source_id": s(m.source_id),
            "source_line_id": s(m.source_line_id), "unit_cost": None if m.unit_cost is None else f"{m.unit_cost:.2f}", "is_practice": m.is_practice,
            "reverses_id": s(m.reverses_id), "reversed_by_id": s(m.reversed_by_id), "reason": m.reason,
            "created_at": m.created_at.isoformat(), "created_by": str(m.created_by), "is_opening": m.is_opening}


def _once(request: Request, uow, key: str | None, payload: dict, operation):
    return run_once(uow.tx, uow.principal.business_id, key, method=request.method,
                    route=request.scope["route"].path, payload=payload, operation=operation)


@router.get("/b/{business_id}/stock", response_model=StockPageOut, dependencies=VIEW)
def list_stock(
    uow: BusinessUoW,
    page: Annotated[PageParams, Depends(page_params)],
    q: Annotated[str | None, Query(max_length=100)] = None,
    status: Literal["active", "archived", "all"] = "active",
    only: Literal["no_stock", "price_needed"] | None = None,
    sort: Literal["name", "-name", "on_hand", "-on_hand", "sale_rate", "-sale_rate"] | None = None,
):
    """By code, or by one column over the whole list (`-` for descending); empty values come last both ways (#796)."""
    rows, more = inventory.stock_page(uow, q=q, status=status, only=only, limit=page.limit, offset=page.offset,
                                      sort=sort)
    return {"items": [_item(r) for r in rows], "has_more": more}


@router.get("/b/{business_id}/products/{product_id}/stock", response_model=StockItemOut, dependencies=VIEW)
def product_stock(product_id: str, uow: BusinessUoW):
    return _item(inventory.product_stock(uow, parse_id(product_id)))


@router.post("/b/{business_id}/products/{product_id}/opening-stock", status_code=http.HTTP_201_CREATED,
             response_model=MovementOut, dependencies=EDIT)
def set_opening_stock(
    product_id: str,
    body: OpeningIn,
    request: Request,
    uow: BusinessUoW,
    clock: Annotated[Clock, Depends(get_clock)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
):
    pid = parse_id(product_id)

    def opening():
        movement_id = inventory.set_opening(uow, pid, body.quantity, body.occurred_on, unit_cost=body.unit_cost,
                                            today=clock.today())
        return _movement(_one(uow, movement_id))

    return _once(request, uow, idempotency_key, {"product_id": str(pid), **body.model_dump(mode="json")}, opening)


@router.get("/b/{business_id}/products/{product_id}/stock-movements", response_model=MovementPageOut,
            dependencies=VIEW)
def list_movements(product_id: str, uow: BusinessUoW, page: Annotated[PageParams, Depends(page_params)],
                   practice: bool | None = None):
    rows, more = inventory.movements(uow, parse_id(product_id), limit=page.limit, offset=page.offset,
                                     practice=practice)
    return {"items": [_movement(m) for m in rows], "has_more": more}


@router.post("/b/{business_id}/products/{product_id}/stock-adjustments", status_code=http.HTTP_201_CREATED,
             response_model=MovementOut, dependencies=EDIT)
def adjust_stock(
    product_id: str,
    body: AdjustmentIn,
    request: Request,
    uow: BusinessUoW,
    clock: Annotated[Clock, Depends(get_clock)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
):
    pid = parse_id(product_id)

    def adjust():
        movement_id = inventory.adjust(uow, pid, body.quantity, body.reason, body.occurred_on, today=clock.today())
        return _movement(_one(uow, movement_id))

    return _once(request, uow, idempotency_key, {"product_id": str(pid), **body.model_dump(mode="json")}, adjust)


@router.post("/b/{business_id}/stock-movements/{movement_id}/reversals", status_code=http.HTTP_201_CREATED,
             response_model=MovementOut, dependencies=EDIT)
def reverse_movement(
    movement_id: str,
    body: ReversalIn,
    request: Request,
    uow: BusinessUoW,
    clock: Annotated[Clock, Depends(get_clock)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
):
    mid = parse_id(movement_id)

    def reverse():
        return _movement(_one(uow, inventory.reverse(uow, mid, body.reason, today=clock.today())))

    return _once(request, uow, idempotency_key, {"movement_id": str(mid), **body.model_dump(mode="json")}, reverse)


def _one(uow, movement_id) -> inventory.Movement:
    return inventory.get_movement(uow, movement_id)


# --- The stock file (#989, D-232) --------------------------------------------------------------------------------

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
Sort = Literal["name", "-name", "company", "-company", "hsn", "-hsn", "unit", "-unit", "sale_rate", "-sale_rate",
               "mrp", "-mrp", "gst_rate", "-gst_rate", "in_stock", "-in_stock"]


class StockFileIn(BaseModel):
    """What the Products page is narrowed to, as its list takes it."""

    model_config = ConfigDict(extra="forbid")

    q: Annotated[str, Field(max_length=100)] | None = None
    status: Literal["active", "archived", "all"] = "active"
    company: Annotated[str, Field(max_length=100)] | None = None  # "-": products with no company
    sort: Sort | None = None
    # #989: the ticked products; when given, the file lists only these (all of them this business's, or 404)
    product_ids: Annotated[list[Annotated[str, Field(max_length=40)]], Field(min_length=1, max_length=stock_file.TICKED_MAX)] | None = None


class StockFileOut(BaseModel):
    url: str  # a 60-second link to the file
    name: str


class StockPdfStartOut(BaseModel):
    job_id: str


class StockPdfStatusOut(BaseModel):
    status: Literal["queued", "rendering", "ready", "failed"]
    url: str | None = None
    error_code: str | None = None


def _filters(body: StockFileIn) -> stock_file.Filters:
    ids = tuple(dict.fromkeys(parse_id(x) for x in body.product_ids)) if body.product_ids else None
    return stock_file.Filters(q=body.q, status=body.status, company=body.company, sort=body.sort, ids=ids)


@router.post("/b/{business_id}/stock-file/excel", response_model=StockFileOut, dependencies=VIEW)
def stock_file_excel(body: StockFileIn, uow: BusinessUoW, clock: Annotated[Clock, Depends(get_clock)]):
    """The stock list as an Excel file, made now: one object per business, replaced by each download (the file is a
    view of the records, not a record). 409 stock_off or stock_file_too_big."""
    data, name = stock_file.excel(uow, _filters(body), clock.now())
    business = uow.principal.business_id
    key = key_for(business, "exports", uuid.uuid5(uuid.NAMESPACE_URL, f"kartaa:stock-file:{business}"), "stock.xlsx")
    store = get_store()
    store.put(business, key, data, XLSX)
    return {"url": store.presign_get(business, key, download_name=name), "name": name}


@router.post("/b/{business_id}/stock-file/pdf", status_code=http.HTTP_202_ACCEPTED, response_model=StockPdfStartOut,
             dependencies=VIEW)
def stock_file_pdf(body: StockFileIn, uow: BusinessUoW):
    """Queue the stock list as a PDF; poll the job. Each press makes a new PDF of the list as it is then."""
    return {"job_id": str(stock_file.start_pdf(uow, _filters(body)))}


@router.get("/b/{business_id}/stock-file/pdf/{job_id}", response_model=StockPdfStatusOut, dependencies=VIEW)
def stock_file_pdf_status(job_id: str, uow: BusinessUoW):
    return stock_file.pdf_status(uow, parse_id(job_id))


class CompanyOut(BaseModel):
    name: str
    products: int  # products (not deleted) that name it


@router.get("/b/{business_id}/product-companies", response_model=list[CompanyOut], dependencies=VIEW)
def product_companies(uow: BusinessUoW):
    """Every company the business's products name, for the filter and the company box's suggestions."""
    return [{"name": n, "products": c} for n, c in products.companies(uow)]


class CompanySuggestionOut(BaseModel):
    product_id: str
    code: str
    name: str
    company: str  # a company the business already uses, found as a whole word in the product's name


@router.get("/b/{business_id}/company-suggestions", response_model=list[CompanySuggestionOut], dependencies=VIEW)
def company_suggestions(uow: BusinessUoW):
    """Products with no company whose name holds one the business already uses (#989), for the user to confirm with
    Set company. Nothing is set here."""
    return [{"product_id": str(p.id), "code": p.code, "name": p.name, "company": c}
            for p, c in products.company_suggestions(uow)]
