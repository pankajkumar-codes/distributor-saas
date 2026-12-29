"""The upload parse job (LLD-7 §10) on the job runner.

Runs as the business and user who queued it, in one transaction with the job's own
status. It re-checks that user's role when it runs (they may have left the business or
lost the permission since, as in catalog's import jobs), and it takes the business only
from the claimed job, never from the queue message.
"""

import uuid

from app.modules.identity.interface import member_role
from platform_common import jobs
from platform_common.errors import AppError, Deny
from platform_common.permissions import Permission, has_permission

from platform_common.clock import get_clock

from . import bundles, gstr2b, own_ai, payouts, purchases, reread, uploads

PARSE = "imports.parse"
CLASSIFY_BUNDLE = "imports.bundle_classify"
STAGE_BUNDLE = "imports.bundle_stage"
PURCHASE_PARSE = "imports.purchase_parse"
GSTR2B_PARSE = "imports.gstr2b_parse"
PAYOUT_PARSE = "imports.payout_parse"
OWN_AI_PARSE = "imports.own_ai_parse"


def _upload_id(ctx: jobs.JobContext) -> uuid.UUID:
    """The upload is the job's natural key, read from the job row under RLS (before the `:`, for one read again)."""
    view = jobs.get(ctx.uow, ctx.job_id)
    if view is None or not view.natural_key:
        raise jobs.JobFailed("not_found")
    return uuid.UUID(view.natural_key.split(":")[0])


def _parse_gave_up(ctx: jobs.JobContext) -> None:
    """Every attempt ended without an answer (#945): the file is refused in plain words rather than left "Reading"."""
    _settle(ctx, _upload_id(ctx), "gave_up")


@jobs.handler(PARSE, gave_up=_parse_gave_up)
def parse(ctx: jobs.JobContext) -> dict:
    upload_id = _upload_id(ctx)
    p = ctx.uow.principal
    if not has_permission(member_role(ctx.uow.tx, p.business_id, p.user_id), Permission.UPLOADS_CREATE):
        try:
            if uploads.get(ctx.uow, upload_id).status == "received":
                uploads.reject(ctx.uow, upload_id, "not_allowed")
        except (AppError, Deny):
            pass
        return {"upload_id": str(upload_id), "status": "rejected"}
    try:
        with ctx.uow.tx.begin_nested():
            done = uploads.process(ctx.uow, upload_id)
    except (AppError, Deny) as exc:
        # A file we cannot use is settled here, so the screen sees one status. A JobFailed
        # would roll this transaction back and leave the upload "received".
        code = getattr(exc, "code", None) or "read_failed"
        _settle(ctx, upload_id, "read_failed")
        return {"upload_id": str(upload_id), "status": "rejected", "error": str(code)}
    except Exception:
        if ctx.attempt >= jobs.MAX_ATTEMPTS:
            _settle(ctx, upload_id, "read_failed")
            return {"upload_id": str(upload_id), "status": "rejected", "error": "read_failed"}
        raise  # rolled back, retried
    return {"upload_id": str(upload_id), "status": done.status}


@jobs.handler(reread.JOB, gave_up=_parse_gave_up)
def read_again(ctx: jobs.JobContext) -> dict:
    """An upload an older version read, read again (#935): the same work under its own job, since the first one is done."""
    return parse(ctx)


def _settle(ctx: jobs.JobContext, upload_id: uuid.UUID, reason: str) -> None:
    try:
        if uploads.get(ctx.uow, upload_id).status == "received":
            uploads.reject(ctx.uow, upload_id, reason)
    except (AppError, Deny):
        pass


def _bundle_job(ctx: jobs.JobContext, work, wait_for: str) -> dict:
    """Run one bundle step as the user who asked for it, after re-checking their role, like the parse job. A bundle we
    cannot use is settled as rejected here, so the screen sees one status; an unexpected fault is retried and, on the
    last attempt, settled the same way."""
    bundle_id = _upload_id(ctx)
    p = ctx.uow.principal
    today = get_clock().today()

    def settle(reason: str) -> dict:
        try:
            if bundles.get(ctx.uow, bundle_id).status == wait_for:
                bundles._reject(ctx.uow, bundle_id, reason)
        except (AppError, Deny):
            pass
        return {"bundle_id": str(bundle_id), "status": "rejected", "error": reason}

    if not has_permission(member_role(ctx.uow.tx, p.business_id, p.user_id), Permission.UPLOADS_CREATE):
        return settle("not_allowed")
    try:
        with ctx.uow.tx.begin_nested():
            done = work(ctx.uow, bundle_id, today)
    except (AppError, Deny):
        return settle("read_failed")
    except Exception:
        if ctx.attempt >= jobs.MAX_ATTEMPTS:
            return settle("read_failed")
        raise  # rolled back, retried
    return {"bundle_id": str(bundle_id), "status": done.status}


def _bundle_gave_up(ctx: jobs.JobContext) -> None:
    bundle_id = _upload_id(ctx)
    if bundles.get(ctx.uow, bundle_id).status in ("received", "staging"):
        bundles._reject(ctx.uow, bundle_id, "read_failed")


def _file_gave_up(files):
    """The same for a file with its own page (a purchase bill, a GSTR-2B, a payout file, an invoice photo)."""
    def gave_up(ctx: jobs.JobContext) -> None:
        file_id = _upload_id(ctx)
        if files.get_file(ctx.uow, file_id).status == "received":
            files.reject(ctx.uow, file_id, "read_failed")
    return gave_up


@jobs.handler(CLASSIFY_BUNDLE, gave_up=_bundle_gave_up)
def classify_bundle(ctx: jobs.JobContext) -> dict:
    return _bundle_job(ctx, bundles.process, "received")


@jobs.handler(STAGE_BUNDLE, gave_up=_bundle_gave_up)
def stage_bundle(ctx: jobs.JobContext) -> dict:
    return _bundle_job(ctx, bundles.stage, "staging")


@jobs.handler(PURCHASE_PARSE, gave_up=_file_gave_up(purchases))
def parse_purchase(ctx: jobs.JobContext) -> dict:
    """Reads one purchase file into drafts, like `parse` does for an upload: the queuing user's role is re-checked, a
    file we cannot use is settled as rejected, an unexpected fault is retried and on the last attempt settled."""
    file_id = _upload_id(ctx)
    p = ctx.uow.principal

    def settle(reason: str) -> dict:
        try:
            if purchases.get_file(ctx.uow, file_id).status == "received":
                purchases.reject(ctx.uow, file_id, reason)
        except (AppError, Deny):
            pass
        return {"file_id": str(file_id), "status": "rejected", "error": reason}

    if not has_permission(member_role(ctx.uow.tx, p.business_id, p.user_id), Permission.UPLOADS_CREATE):
        return settle("not_allowed")
    try:
        with ctx.uow.tx.begin_nested():
            done = purchases.process_or_settled(ctx.uow, file_id)
    except (AppError, Deny):
        return settle("read_failed")
    except Exception:
        if ctx.attempt >= jobs.MAX_ATTEMPTS:
            return settle("read_failed")
        raise  # rolled back, retried
    return {"file_id": str(file_id), "status": done.status}


@jobs.handler(OWN_AI_PARSE, gave_up=_file_gave_up(own_ai))
def parse_own_ai(ctx: jobs.JobContext) -> dict:
    """Reads one own sales invoice file with AI into drafts (#732), like `parse_purchase`: the queuing user's role is
    re-checked, a file we cannot use is settled as rejected, an unexpected fault is retried and on the last attempt
    settled."""
    file_id = _upload_id(ctx)
    p = ctx.uow.principal

    def settle(reason: str) -> dict:
        try:
            if own_ai.get_file(ctx.uow, file_id).status == "received":
                own_ai.reject(ctx.uow, file_id, reason)
        except (AppError, Deny):
            pass
        return {"file_id": str(file_id), "status": "rejected", "error": reason}

    if not has_permission(member_role(ctx.uow.tx, p.business_id, p.user_id), Permission.UPLOADS_CREATE):
        return settle("not_allowed")
    try:
        with ctx.uow.tx.begin_nested():
            done = own_ai.process(ctx.uow, file_id)
    except (AppError, Deny):
        return settle("read_failed")
    except Exception:
        if ctx.attempt >= jobs.MAX_ATTEMPTS:
            return settle("read_failed")
        raise  # rolled back, retried
    return {"file_id": str(file_id), "status": done.status}


@jobs.handler(GSTR2B_PARSE, gave_up=_file_gave_up(gstr2b))
def parse_gstr2b(ctx: jobs.JobContext) -> dict:
    """Reads one GSTR-2B file (#597), like `parse_purchase`: the queuing user's role is re-checked, a file we cannot
    use is settled as rejected, an unexpected fault is retried and on the last attempt settled."""
    file_id = _upload_id(ctx)
    p = ctx.uow.principal

    def settle(reason: str) -> dict:
        try:
            if gstr2b.get_file(ctx.uow, file_id).status == "received":
                gstr2b.reject(ctx.uow, file_id, reason)
        except (AppError, Deny):
            pass
        return {"file_id": str(file_id), "status": "rejected", "error": reason}

    if not has_permission(member_role(ctx.uow.tx, p.business_id, p.user_id), Permission.UPLOADS_CREATE):
        return settle("not_allowed")
    try:
        with ctx.uow.tx.begin_nested():
            done = gstr2b.process(ctx.uow, file_id, get_clock().today())
    except (AppError, Deny):
        return settle("read_failed")
    except Exception:
        if ctx.attempt >= jobs.MAX_ATTEMPTS:
            return settle("read_failed")
        raise  # rolled back, retried
    return {"file_id": str(file_id), "status": done.status}


@jobs.handler(PAYOUT_PARSE, gave_up=_file_gave_up(payouts))
def parse_payout(ctx: jobs.JobContext) -> dict:
    """Reads one marketplace payout file (#647), like `parse_gstr2b`: the queuing user's role is re-checked, a file we
    cannot use is settled as rejected, an unexpected fault is retried and on the last attempt settled."""
    file_id = _upload_id(ctx)
    p = ctx.uow.principal

    def settle(reason: str) -> dict:
        try:
            if payouts.get_file(ctx.uow, file_id).status == "received":
                payouts.reject(ctx.uow, file_id, reason)
        except (AppError, Deny):
            pass
        return {"file_id": str(file_id), "status": "rejected", "error": reason}

    if not has_permission(member_role(ctx.uow.tx, p.business_id, p.user_id), Permission.UPLOADS_CREATE):
        return settle("not_allowed")
    try:
        with ctx.uow.tx.begin_nested():
            done = payouts.process(ctx.uow, file_id, get_clock().today())
    except (AppError, Deny):
        return settle("read_failed")
    except Exception:
        if ctx.attempt >= jobs.MAX_ATTEMPTS:
            return settle("read_failed")
        raise  # rolled back, retried
    return {"file_id": str(file_id), "status": done.status}
