"""sales' part of "Download all your data" (issue #699): issued documents, drafts, payments, and their PDFs.

Read under the caller's tenant transaction, so row-level security keeps it to the bound business.

`export_files` hands back the PDF of every issued document that has one ready. A document with no ready
PDF (never asked for, still rendering, failed, or made before the invoice was cancelled) gets one asked
for now through the same path as the Download PDF button (`document_pdf.queue`, which reuses a render
already under way), at most `limit` of them per export; the export lists those as still to come, and the
next export a few minutes later includes them.
"""

import uuid

from sqlalchemy import text

from platform_common import jobs, render
from platform_common.data_export import File, Table, dump, safe_name
from platform_common.uow import UnitOfWork

from . import document_pdf
from .cancel import cancellation

_KIND = {"invoice": "invoice", "credit_note": "credit-note", "debit_note": "debit-note"}


def export_tables(tx) -> list[Table]:
    def d(table: str, order_by: str) -> Table:
        return dump(tx, table, folder="sales", order_by=order_by)

    return [
        d("sales.documents", "finalized_at, id"),
        d("sales.document_lines", "document_id, line_no"),
        d("sales.document_line_taxes", "line_id, component"),
        d("sales.document_cancellations", "cancelled_at, id"),
        d("sales.pos_overrides", "document_id"),
        d("sales.payments", "recorded_at, id"),
        d("sales.payment_removals", "removed_at, payment_id"),
        d("sales.payment_settings", "business_id"),
        d("sales.bank_accounts", "business_id, position"),
        d("sales.number_series", "created_at, id"),
        d("sales.drafts", "created_at, id"),
        d("sales.draft_lines", "draft_id, line_no"),
    ]


def _ready(uow: UnitOfWork, document_id: uuid.UUID) -> uuid.UUID | None:
    """The render ID of this document's current PDF, or None if there is no usable one."""
    b = uow.principal.business_id
    last = jobs.latest(uow, document_pdf.JOB, f"{document_id}:")
    if last is None or last.status != "done":
        return None
    cancel = cancellation(uow.tx, b, document_id)
    if cancel is not None and last.created_at < cancel.cancelled_at:
        return None  # made before the cancel: it doesn't say CANCELLED
    return last.id if render.is_rendered(b, last.id) else None


def export_files(uow: UnitOfWork, limit: int) -> tuple[list[File], int]:
    """(the ready PDFs, how many documents are still waiting for theirs). Asks for at most `limit` new PDFs."""
    b = uow.principal.business_id
    files: list[File] = []
    waiting = asked = 0
    docs = uow.tx.execute(text(
        "select id, kind, is_practice, doc_number, doc_date from sales.documents order by doc_date, finalized_at, id"
    )).all()
    for d in docs:
        render_id = _ready(uow, d.id)
        if render_id is None:
            waiting += 1
            last = jobs.latest(uow, document_pdf.JOB, f"{d.id}:")
            in_progress = last is not None and last.status not in ("done", "failed")
            if not in_progress and asked < limit:
                document_pdf.queue(uow, d.id)
                asked += 1
            continue
        kind = ("practice-" if d.is_practice else "") + _KIND.get(d.kind, d.kind)
        name = safe_name(f"{d.doc_date:%Y-%m-%d}-{kind}-{d.doc_number}", str(d.id)) + ".pdf"
        files.append(File(f"sales/pdf/{name}", render.document_key(b, render_id)))
    return files, waiting
