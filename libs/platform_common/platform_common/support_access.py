"""What support may read under an owner's grant (LLD-2 §6.2, D-195).

The owner picks sections of the business when giving access, and support can open those and nothing else. `ROUTES` is the
whole list of what a support session can ever read: `business_uow` refuses any route that is not here, any route whose
sections the grant does not have, and anything but a GET. So a new route is closed to support until someone adds it.

`page` is what the owner's audit log calls the visit ("Viewed Customers"). It is None for a request that only helps
another page, such as which switches are on: those are recorded like every other request, and the log shows them only when
no page was opened near them. Links to files (the GSTR-1 file, Excel, PDF) are left out on purpose: support reads on screen
and takes nothing away.
"""

from dataclasses import dataclass

# Code -> the name the owner sees. The codes are stored (identity.support_grants.sections has the same list in a check).
SECTIONS: dict[str, str] = {
    "customers": "Customers",
    "products": "Products and stock",
    "invoices": "Sales invoices",
    "purchases": "Purchase invoices",
    "uploads": "Uploaded reports",
    "returns": "GST filing",
    "settings": "Business settings",
}


@dataclass(frozen=True)
class Readable:
    sections: frozenset[str]
    page: str | None


def _r(page: str | None, *sections: str) -> Readable:
    if unknown := set(sections) - set(SECTIONS):
        raise RuntimeError(f"unknown support sections {sorted(unknown)}")
    return Readable(frozenset(sections), page)


_CUSTOMER = _r("a customer", "customers")
_PRODUCT = _r("a product", "products")
_INVOICE = _r("a sales invoice", "invoices")
_PURCHASES = _r("Purchase invoices", "purchases")
_PURCHASE = _r("a purchase invoice", "purchases")
_GSTR2B = _r("GSTR-2B matching", "purchases")
_NOTES = _r("Supplier notes", "purchases")
_UPLOADS = _r("Uploaded reports", "uploads")
_RUN = _r("an uploaded report", "uploads")
_OWN_AI = _r("sales invoices read by AI", "uploads")
_PAYOUTS = _r("Marketplace payouts", "uploads")
_RETURN = _r("a GSTR-1 return", "returns")
_WORKSHEET = _r("a GSTR-3B worksheet", "returns")
_ANNUAL = _r("Annual returns", "returns")
_SETTINGS = _r("Business settings", "settings")

_B = "/b/{business_id}"
ROUTES: dict[str, Readable] = {
    _B + path: readable
    for path, readable in {
        "/customers": _r("Customers", "customers"),
        "/customers/{customer_id}": _CUSTOMER,
        "/products": _r("Products", "products"),
        "/products/{product_id}": _PRODUCT,
        "/products/{product_id}/stock": _PRODUCT,
        "/products/{product_id}/stock-movements": _PRODUCT,
        "/stock": _r("Products", "products"),
        "/product-companies": _r(None, "products"),
        "/company-suggestions": _r(None, "products"),
        "/stock-file/pdf/{job_id}": _r(None, "products"),
        "/units": _r(None, "products", "settings"),
        "/documents": _r("Issued invoices", "invoices"),
        "/documents/{document_id}": _INVOICE,
        "/documents/{document_id}/credit": _INVOICE,
        "/documents/{document_id}/payments": _INVOICE,
        "/drafts": _r("Draft invoices", "invoices"),
        "/receivables": _r("Money owed", "invoices"),
        "/receivables/invoices": _r("Money owed by a customer", "invoices"),
        "/payments/settings": _r(None, "invoices", "settings"),
        "/purchase-invoices": _PURCHASES,
        "/purchase-drafts": _PURCHASES,
        "/purchase-files": _PURCHASES,
        "/purchase-files/{file_id}": _PURCHASES,
        "/purchase-drafts/{draft_id}": _PURCHASE,
        "/purchase-invoices/{review_id}": _PURCHASE,
        "/purchase-notes": _NOTES,
        "/purchase-invoices/{review_id}/notes": _PURCHASE,
        "/purchase-code-check": _r(None, "purchases"),
        "/purchase-duplicate-check": _r(None, "purchases"),
        "/gstr2b": _GSTR2B,
        "/gstr2b/files/{file_id}": _GSTR2B,
        "/gstr2b/periods/{period}": _GSTR2B,
        "/uploads": _UPLOADS,
        "/uploads/none-this-month": _UPLOADS,
        "/uploads/{upload_id}": _UPLOADS,
        "/upload-sections": _UPLOADS,
        "/upload-bundles": _UPLOADS,
        "/upload-bundles/{bundle_id}": _UPLOADS,
        "/marketplace-coverage": _UPLOADS,
        "/runs/{run_id}": _RUN,
        "/runs/{run_id}/rows": _RUN,
        "/runs/{run_id}/confirm-check": _RUN,
        "/own-invoices/crosscheck": _r("Uploaded invoices checked against issued ones", "uploads"),
        "/own-ai-status": _r(None, "uploads"),
        "/own-ai-files": _UPLOADS,
        "/own-ai-files/{file_id}": _UPLOADS,
        "/own-ai-drafts": _UPLOADS,
        "/own-ai-drafts/{draft_id}": _OWN_AI,
        "/payouts": _PAYOUTS,
        "/payouts/files/{file_id}": _PAYOUTS,
        "/payouts/{marketplace}/months/{month}": _PAYOUTS,
        "/returns": _r("Your GST filing", "returns"),
        "/returns/{instance_id}": _RETURN,
        "/returns/{instance_id}/sections/{section}": _RETURN,
        "/returns/{instance_id}/table13": _RETURN,
        "/returns/{instance_id}/worksheet": _WORKSHEET,
        "/returns/{instance_id}/worksheet/rows": _WORKSHEET,
        "/returns/{instance_id}/worksheet/purchases": _WORKSHEET,
        "/period-gate": _r("File from own invoices", "returns"),
        "/period-files": _r("Monthly/quarterly files", "returns"),
        "/annual-returns": _ANNUAL,
        "/annual-returns/{fy}": _ANNUAL,
        "/plan": _r(None, "returns"),
        "/profile": _SETTINGS,
        "/filing-profile": _r(None, "returns", "settings"),
        "/channels": _r(None, "uploads", "returns", "settings"),
        "/marketplace-settings": _SETTINGS,
        "/numbering": _r(None, "invoices", "settings"),
        "/logo": _SETTINGS,
        "/signature": _SETTINGS,
    }.items()
}


def may_read(method: str, route_template: str | None, sections: frozenset[str]) -> bool:
    """Whether a support session whose grant covers `sections` may make this request."""
    readable = ROUTES.get(route_template or "")
    return method == "GET" and readable is not None and bool(readable.sections & sections)
