"""What sales offers the rest of the app: the "Download all your data" pieces (issue #699), and whether the business has
issued an invoice yet (issue #839)."""

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..data_export import export_files, export_tables


def has_live_invoice(tx: Session) -> bool:
    """The bound business has issued an invoice with a live number. Practice invoices don't count."""
    return bool(tx.execute(text(
        "select exists (select 1 from sales.documents where kind = 'invoice' and not is_practice"
        " and business_id = nullif(current_setting('app.tenant_id', true), '')::uuid)"
    )).scalar())


__all__ = ["export_files", "export_tables", "has_live_invoice"]
