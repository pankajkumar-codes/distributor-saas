"""The unit of the catalog product a marketplace line's SKU names (D-127, issue #544, slice F2b).

Only Flipkart's Sales Report has a SKU (a cash back note takes the SKU of its order's sale, so it lands on the same Table 12
row, #906); Meesho's has no SKU and no product name, so its lines never match here and take the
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
    rows += tx.execute(
        text("select distinct on (d.id, w.id) d.id as source_id, r.filename || ' row ' || w.row_number as source_ref,"
             " s.normalized ->> 'sku' as sku from imports.documents d"
             " join imports.document_lines l on l.document_id = d.id and l.business_id = d.business_id"
             " join imports.import_rows w on w.id = l.source_row_id and w.business_id = d.business_id"
             " join imports.import_runs r on r.id = w.run_id and r.business_id = d.business_id"
             " join imports.import_rows s on s.business_id = d.business_id"
             "   and s.normalized ->> 'order_item_id' = w.normalized ->> 'order_item_id'"
             " join imports.import_runs sr on sr.id = s.run_id and sr.business_id = d.business_id"
             "   and sr.marketplace = 'flipkart' and sr.report_type = 'orders' and sr.status in ('staged', 'confirmed')"
             " where d.note_type like 'bank_offer%' and nullif(btrim(s.normalized ->> 'sku'), '') is not null"
             " and d.id in :ids order by d.id, w.id, sr.uploaded_at, s.row_number").bindparams(
            bindparam("ids", expanding=True)), {"ids": document_ids}).all()
    units = units_by_code(tx, [r.sku for r in rows])
    return {(str(r.source_id), r.source_ref): units[r.sku.strip().casefold()]
            for r in rows if r.sku.strip().casefold() in units}
