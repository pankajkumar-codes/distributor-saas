"""The unit of the catalog product a marketplace line's SKU names (D-127, issue #544, slice F2b).

Only Flipkart's report has a SKU; Meesho's has no SKU and no product name, so its lines never match here and take the
seller's default unit. The match is exact on the product's code (spaces trimmed, case ignored) against an active product
of the bound business. Read-only; nothing is stored on the confirmed documents, so adding a product later changes the
next build and needs no new upload.
"""

import uuid

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from app.modules.catalog.interface import units_by_code


def units_for_lines(tx: Session, document_ids: list[uuid.UUID]) -> dict[tuple[str, str], str]:
    """For the marketplace documents `document_ids`: (document id, source ref) -> the matched product's unit, for each
    line whose SKU matches. A line with no SKU or no matching product is left out."""
    if not document_ids:
        return {}
    rows = tx.execute(
        text("select source_id, source_ref, sku from imports.v_filing_lines"
             " where source_kind = 'marketplace_row' and sku is not null and source_id in :ids").bindparams(
            bindparam("ids", expanding=True)), {"ids": document_ids}).all()
    units = units_by_code(tx, [r.sku for r in rows])
    return {(str(r.source_id), r.source_ref): units[r.sku.strip().casefold()]
            for r in rows if r.sku.strip().casefold() in units}
