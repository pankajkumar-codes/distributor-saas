"""Reading an uploaded file again after an update (#935).

An upload is read once, by the version of Kartaa running that day. When a later version can read it better, the old answer
used to stay for good. `read_version` names what read a file: the code of the readers and the import settings (refdata
`imports.*`) in force that day. An upload read by anything else is due to be read again, once, when it is:

- refused, or read without making a preview (an invoice list, a marketplace's summary: storing one twice adds nothing); or
- a preview still waiting to be added to the returns, on which the seller has decided nothing.

A row already in a return is never touched: a confirmed run stays, and `staging.stage` answers with it for the same bytes. A
preview with a decided row stays as it is, so no decision is lost. The old preview is discarded (kept, not erased) and the
ordinary parse job reads the stored file afresh.
"""

import hashlib
import uuid
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

from sqlalchemy import text

from app.modules.refdata import digest_on
from platform_common import audit, jobs
from platform_common.errors import Conflict
from platform_common.uow import UnitOfWork

from . import runs

JOB = "imports.read_again"
AT_ONCE = 100  # files one request sends back to be read; the page asks again while any is left
_HERE = Path(__file__).parent
_READING = ("parsing", "pdf", "readers", "contents.py", "doc_numbers.py", "reading.py", "side_files.py", "summaries.py")
# Reading it again can't help: who uploaded it, bytes that aren't the ones chosen, a photo no reader here takes, or a file
# the seller has said is not a GST invoice (#949).
_FINAL = ("not_allowed", "upload_changed", "photo", "non_gst_by_seller", "bill_by_seller")


@lru_cache(maxsize=1)
def _code() -> str:
    """A digest of the code that reads files, so no one has to remember to raise a version number."""
    h = hashlib.sha256()
    for name in _READING:
        at = _HERE / name
        for f in sorted(at.rglob("*.py")) if at.is_dir() else [at]:
            if "tests" not in f.parts:
                h.update(f.relative_to(_HERE).as_posix().encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


def version(uow: UnitOfWork, today: date) -> str:
    return hashlib.sha256(f"{_code()}:{digest_on(uow.tx, 'imports.', today)}".encode()).hexdigest()


_DUE = (
    "select u.id, u.status, u.reject_reason, u.read_version, u.updated_at from imports.uploads u where u.business_id = :b and u.raw_deleted_at is null"
    " and u.read_version is distinct from :v and ("
    " (u.status = 'rejected' and not u.reject_reason = any(:final))"
    " or (u.status = 'parsed' and u.run_id is null)"
    " or (u.status = 'parsed' and exists (select 1 from imports.import_runs r where r.upload_id = u.id"
    "      and r.business_id = u.business_id and r.status = 'staged')"
    "     and not exists (select 1 from imports.import_runs r join imports.import_rows w on w.run_id = r.id"
    "      and w.business_id = r.business_id join imports.row_resolutions d on d.row_id = w.id and d.business_id = w.business_id"
    "      where r.upload_id = u.id and r.business_id = u.business_id and r.status = 'staged')))"
)


def due(uow: UnitOfWork, upload_ids: list[uuid.UUID], today: date) -> set[uuid.UUID]:
    """Which of these uploads an update may read better than they were read."""
    if not upload_ids:
        return set()
    return set(uow.tx.execute(text(_DUE + " and u.id = any(:ids)"),
                              {**_params(uow, today), "ids": list(upload_ids)}).scalars())


def _params(uow: UnitOfWork, today: date) -> dict:
    return {"b": uow.principal.business_id, "v": version(uow, today), "final": list(_FINAL)}


def read_again(uow: UnitOfWork, today: date) -> int:
    """Sends every upload that is due back to the parse job, oldest first, and returns how many. Two calls at once take
    different uploads, and an upload read again carries today's version, so a repeat finds nothing."""
    from . import uploads

    found = uow.tx.execute(text(_DUE + " order by u.created_at, u.id limit :n for update of u skip locked"),
                           {**_params(uow, today), "n": AT_ONCE}).all()
    v = version(uow, today)
    for upload_id, *was in found:
        staged = uow.tx.execute(text("select id from imports.import_runs where upload_id = :u and business_id = :b"
                                     " and status = 'staged'"), {"u": upload_id, "b": uow.principal.business_id})
        for run_id in staged.scalars().all():
            runs.discard_run(uow, run_id)
        uploads.back_to_received(uow, upload_id)
        audit.record(uow, "imports.upload_read_again", "upload", upload_id, data=_first_reading(upload_id, v, *was))
        jobs.create(uow, JOB, natural_key=f"{upload_id}:{v}")
    return len(found)


def try_again(uow: UnitOfWork, upload_id: uuid.UUID) -> uuid.UUID:
    """A file still waiting to be read, sent again because someone asked (#945). Its job gets another message; if that job
    has ended without an answer, a new one takes its place. A job already running is left to finish: the claim lets one
    worker read a file, so asking twice never makes two previews."""
    from . import bundles, uploads

    if uploads.get(uow, upload_id, lock=True).status != "received":
        raise Conflict("upload_not_waiting", "This file isn't waiting to be read")
    found = [j for t in (bundles.PARSE_JOB, JOB) if (j := jobs.latest(uow, t, str(upload_id))) is not None]
    last = max(found, key=lambda j: j.created_at, default=None)
    audit.record(uow, "imports.upload_try_again", "upload", upload_id, data={"upload_id": str(upload_id)})
    if last is None or last.status in ("done", "failed"):
        return jobs.create(uow, JOB, natural_key=f"{upload_id}:after:{last.id if last else 'none'}")
    jobs.send_again(uow, last.id)
    return last.id


def _first_reading(upload_id: uuid.UUID, now: str, status: str, reason: str | None, by: str | None, at: datetime) -> dict:
    """What the reading being replaced said, by which version and when: the upload shows only its latest reading, so the
    earlier ones stay on record here. Its preview's rows stay too, on the discarded run."""
    return {"upload_id": str(upload_id), "was": status, "reason": reason, "read_version": by or "before D-218",
            "read_at": at.isoformat(), "new_version": now}
