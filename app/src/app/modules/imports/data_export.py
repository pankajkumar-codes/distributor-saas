"""imports' part of "Download all your data" (issue #699): uploads, the rows confirmed from them, purchases.

Read under the caller's tenant transaction, so row-level security keeps it to the bound business.
Staged rows of a marketplace report (import_runs, import_rows) are left out: they are working copies of
files the business uploaded and keeps itself; the documents confirmed from them are in. Purchase bills
(PDFs and photos) are copied into the ZIP while their file is still stored.
"""

from sqlalchemy import text

from platform_common.data_export import File, Table, dump, safe_name


def export_tables(tx) -> list[Table]:
    def d(table: str, order_by: str) -> Table:
        return dump(tx, table, folder="uploads", order_by=order_by)

    return [
        d("imports.uploads", "created_at, id"),
        d("imports.documents", "created_at, id"),
        d("imports.document_lines", "created_at, id"),
        d("imports.period_confirmations", "created_at, id"),
        d("imports.purchase_files", "created_at, id"),
        d("imports.purchase_drafts", "created_at, id"),
        d("imports.purchase_draft_lines", "draft_id, line_no"),
        d("imports.purchase_reviews", "created_at, id"),
        d("imports.purchase_review_lines", "review_id, line_no"),
        d("imports.purchase_notes", "created_at, id"),
        d("imports.own_ai_files", "created_at, id"),
        d("imports.own_ai_drafts", "created_at, id"),
        d("imports.own_ai_reviews", "created_at, id"),
        d("imports.gstr2b_files", "created_at, id"),
        d("imports.gstr2b_records", "file_id, position"),
        d("imports.marketplace_doc_numbers", "upload_id, row_number"),
        d("imports.marketplace_summaries", "created_at, id"),
        d("imports.payout_files", "created_at, id"),
        d("imports.payout_lines", "file_id, row_number"),
    ]


def export_files(tx) -> list[File]:
    """Each received purchase bill: uploads/purchase-bills/<date>-<id>-<file name>; each received own sales invoice
    file read by AI (#732): uploads/own-invoices-ai/<date>-<id>-<file name>."""
    return [
        File(f"uploads/purchase-bills/{r.created_at:%Y-%m-%d}-{r.id}-{safe_name(r.file_name, 'bill')}", r.s3_key)
        for r in tx.execute(text(
            "select id, s3_key, file_name, created_at from imports.purchase_files"
            " where status in ('received', 'read') order by created_at, id"
        ))
    ] + [
        File(f"uploads/own-invoices-ai/{r.created_at:%Y-%m-%d}-{r.id}-{safe_name(r.file_name, 'invoice')}", r.s3_key)
        for r in tx.execute(text(
            "select id, s3_key, file_name, created_at from imports.own_ai_files"
            " where status in ('received', 'read') order by created_at, id"
        ))
    ]
