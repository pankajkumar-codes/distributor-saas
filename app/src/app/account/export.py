"""Download all your data (issue #699, docs/ACCOUNT_CLOSURE.md).

`start` writes the `business.data_export` audit row and queues one `account.data_export` job in the same unit of
work. While an export is still being made, asking again returns that one instead of starting a second. The job
runs as the owner who asked, re-checks that they still hold `business.export`, and asks every module for its part
through its interface:

    <module>/<table>.csv     every row of the module's own tables that row-level security shows this business
    sales/pdf/*.pdf          each issued document's PDF that is ready (sales asks for the missing ones now)
    returns/files/*          every GSTR-1 / IFF file made, returns/period-files/* every period workbook
    uploads/purchase-bills/* each purchase bill still stored
    README.txt               what each folder holds, when it was made, and what is still to come

The ZIP goes to `data-exports/b/<business>/<job>/kartaa-data.zip`, which S3 expires after
`account.data_export.keep_days` (the storage module's lifecycle rule uses the same number); `status` hands out a
60-second link to it. Nothing here takes a business or object ID from the client: the business is the unit of work's,
and every module reads under row-level security.
"""

import tempfile
import uuid
import zipfile
from datetime import timedelta

from app.modules.business import interface as business
from app.modules.catalog import interface as catalog
from app.modules.filing import interface as filing
from app.modules.identity import interface as identity
from app.modules.imports import interface as imports
from app.modules.refdata import value_on
from app.modules.sales import interface as sales
from platform_common import audit, jobs
from platform_common.clock import IST, get_clock
from platform_common.data_export import File, Table
from platform_common.errors import Deny
from platform_common.ids import uuid7
from platform_common.permissions import Permission, has_permission
from platform_common.storage import get_store, key_for
from platform_common.uow import UnitOfWork

JOB = "account.data_export"
AREA = "data-exports"
FILE_NAME = "kartaa-data.zip"
ENABLED = "account.data_export.enabled"
KEEP_DAYS = "account.data_export.keep_days"
MAX_NEW_PDFS = "account.data_export.max_new_pdfs"
MAX_BYTES = "account.data_export.max_bytes"
SPOOL_BYTES = 16 * 1024 * 1024  # above this the ZIP is built in the worker's /tmp, not in memory


def enabled(tx, today) -> bool:
    return value_on(tx, ENABLED, today) is True


def start(uow: UnitOfWork) -> uuid.UUID:
    """The export being made, or a new one."""
    last = jobs.latest(uow, JOB, "")
    if last is not None and last.status not in ("done", "failed"):
        return last.id
    audit.record(uow, "business.data_export", "business", uow.principal.business_id)
    return jobs.create(uow, JOB, natural_key=str(uuid7()))


def status(uow: UnitOfWork, job_id: uuid.UUID | None = None) -> dict:
    """none (never exported), preparing, ready (60-second link), expired (export again) or failed. `job_id` None:
    the latest export. Anything that isn't one of this business's data exports is a 404."""
    job = jobs.latest(uow, JOB, "") if job_id is None else jobs.get(uow, job_id)
    if job_id is None and job is None:
        return {"status": "none"}
    if job is None or job.type != JOB:
        raise Deny("not_found")
    out: dict = {"job_id": str(job.id), "requested_at": job.created_at}
    if job.status == "failed":
        return {**out, "status": "failed", "error_code": job.error_code}
    if job.status != "done":
        return {**out, "status": "preparing"}
    b = uow.principal.business_id
    keep = timedelta(days=int(value_on(uow.tx, KEEP_DAYS, get_clock().today())))
    key = key_for(b, AREA, job.id, FILE_NAME)
    result = job.result or {}
    out |= {"finished_at": job.updated_at, "expires_at": job.updated_at + keep,
            "size_bytes": result.get("size_bytes"), "pdfs_waiting": result.get("pdfs_waiting", 0)}
    if get_clock().now() - job.updated_at > keep or get_store().head(b, key) is None:
        return {**out, "status": "expired"}
    stamp = f"{job.updated_at.astimezone(IST):%Y-%m-%d}"
    url = get_store().presign_get(b, key, download_name=f"kartaa-data-{stamp}.zip")
    return {**out, "status": "ready", "url": url}


def recent_ready(uow: UnitOfWork, since) -> bool:
    """True if this business's latest export finished at or after `since` and its ZIP is still stored. Closing needs
    one (account.closure.export_max_age_days)."""
    job = jobs.latest(uow, JOB, "")
    if job is None or job.status != "done" or job.updated_at < since:
        return False
    b = uow.principal.business_id
    return get_store().head(b, key_for(b, AREA, job.id, FILE_NAME)) is not None


def _readme(made_at, tables: list[Table], copied: int, missing: list[File], pdfs_waiting: int) -> str:
    lines = [
        "Kartaa: all your business data",
        f"Made on {made_at.astimezone(IST):%d %b %Y at %H:%M} IST.",
        "",
        "Keep this file safe. GST law asks you to keep your accounts and records for 72 months",
        "(CGST Act section 36). Kartaa is a tool, not your record keeper.",
        "",
        "Folders",
        "  business/   your business profile, invoice number settings, marketplaces",
        "  catalog/    products, tax rates, customers, stock movements",
        "  sales/      issued invoices, credit and debit notes, their lines and taxes, payments, drafts",
        "  sales/pdf/  the PDF of each issued document",
        "  returns/    GST returns, what you marked filed, and every return file Kartaa made for you",
        "  uploads/    marketplace reports and purchase bills you uploaded, and the rows confirmed from them",
        "  team/       your team and the audit log",
        "",
        "Each .csv file opens in Excel. Amounts are in rupees, dates are YYYY-MM-DD, times are in UTC",
        "unless the column says IST.",
        "",
        f"Tables: {len(tables)}. Files copied: {copied}.",
    ]
    if pdfs_waiting:
        lines += ["", f"{pdfs_waiting} invoice or note PDFs were still being made. Their data is in sales/*.csv.",
                  "Prepare your data again in a few minutes to get those PDFs too."]
    if missing:
        lines += ["", "Files no longer stored (their data is still in the CSV files):"]
        lines += [f"  {f.path}" for f in missing]
    return "\r\n".join(lines) + "\r\n"


def _unique(path: str, used: set[str]) -> str:
    if path not in used:
        return path
    stem, dot, ext = path.rpartition(".")
    n = 2
    while f"{stem}-{n}{dot}{ext}" in used:
        n += 1
    return f"{stem}-{n}{dot}{ext}"


@jobs.handler(JOB)
def run(ctx: jobs.JobContext) -> dict:
    uow, p = ctx.uow, ctx.uow.principal
    today = get_clock().today()
    # The job runs as whoever asked, a moment later; they may have lost access, or the switch be off, since.
    if not has_permission(identity.member_role(uow.tx, p.business_id, p.user_id), Permission.BUSINESS_EXPORT):
        raise jobs.JobFailed("not_allowed")
    if not enabled(uow.tx, today):
        raise jobs.JobFailed("not_enabled")
    tables = (business.export_tables(uow.tx) + catalog.export_tables(uow.tx) + sales.export_tables(uow.tx)
              + filing.export_tables(uow.tx) + imports.export_tables(uow.tx) + identity.export_tables(uow))
    pdfs, pdfs_waiting = sales.export_files(uow, int(value_on(uow.tx, MAX_NEW_PDFS, today)))
    files = pdfs + filing.export_files(uow.tx) + imports.export_files(uow.tx)
    store = get_store()
    cap = int(value_on(uow.tx, MAX_BYTES, today))
    used: set[str] = set()
    missing: list[File] = []
    copied = 0
    # Spooled to /tmp past SPOOL_BYTES, and refused past `cap` (ephemeral storage and the worker's memory, which
    # holds the finished file once for the upload, are both bounded: docs/ACCOUNT_CLOSURE.md).
    with tempfile.SpooledTemporaryFile(max_size=SPOOL_BYTES) as buf:
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
            for t in tables:
                path = _unique(t.path, used)
                used.add(path)
                z.writestr(path, t.csv())
                if buf.tell() > cap:
                    raise jobs.JobFailed("too_large")
            for f in files:
                info = store.head(p.business_id, f.key)
                if info is None:
                    missing.append(f)  # e.g. a purchase bill past its keep period
                    continue
                path = _unique(f.path, used)
                used.add(path)
                z.writestr(path, store.get_bytes(p.business_id, f.key))
                copied += 1
                if buf.tell() > cap:
                    raise jobs.JobFailed("too_large")
            z.writestr("README.txt", _readme(get_clock().now(), tables, copied, missing, pdfs_waiting))
        buf.seek(0)
        body = buf.read()
    store.put(p.business_id, key_for(p.business_id, AREA, ctx.job_id, FILE_NAME), body, "application/zip")
    return {"size_bytes": len(body), "tables": len(tables), "files": copied, "pdfs_waiting": pdfs_waiting,
            "missing_files": len(missing)}
