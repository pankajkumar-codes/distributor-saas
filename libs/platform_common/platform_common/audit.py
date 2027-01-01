"""The audit log (LLD-0 §3.6, HLD §5.2).

`record` inserts in the caller's transaction, so the audit row commits or rolls back
with the change it describes. The business, user and support grant come from the unit
of work, never from the caller. `data` passes through a per-action key allowlist:
amounts, emails, phones, codes and tokens are never written to it. Actions in
permissions.REASON_REQUIRED need a non-blank reason (LLD-0 §3.3).
"""

import json
import uuid

from sqlalchemy import text

from .ids import uuid7
from .permissions import REASON_REQUIRED, require_reason

# action -> keys allowed in `data`. An action missing here can't be recorded.
ALLOWED_DATA: dict[str, frozenset[str]] = {
    "auth.signup": frozenset(),
    "auth.signin": frozenset({"totp"}),
    "auth.password_reset": frozenset(),
    "auth.password_change": frozenset(),
    "auth.totp_on": frozenset(),
    "auth.totp_off": frozenset(),
    "auth.totp_nudge_dismissed": frozenset(),  # "Not now" on Home's two-step prompt (D-123, #509)
    "auth.due_reminders_on": frozenset(),  # due-date reminder emails back on for this person (#622)
    "auth.due_reminders_off": frozenset(),  # due-date reminder emails off for this person (#622)
    "auth.tips_on": frozenset(),  # agreed to tips and offers by email, in Settings (#833)
    "auth.tips_off": frozenset(),  # turned tips and offers off (#833)
    # Written by identity.auth_totp_recovery_complete, not by record(): the row is the
    # account's own, and names the support user who removed its TOTP (LLD-2 §6.3).
    "auth.totp_removed_by_support": frozenset({"support_user_id"}),
    "auth.signout": frozenset(),
    "auth.login_deleted": frozenset(),  # Settings > Delete my login (issue #699 part 4); no email kept
    "auth.signout_all": frozenset({"sessions"}),
    # One active session per user: the person said yes to ending the other one (sessions = how many ended), or no.
    "auth.session_replaced": frozenset({"sessions"}),
    "auth.signin_declined": frozenset(),
    "business.create": frozenset({"registration_kind", "invoicing_enabled"}),
    # Business profile (LLD-1 §8.2, L1-13, L1-14).
    "business.profile_update": frozenset({"fields", "round_off_total", "stock_tracking", "invoicing_enabled",
                                          "taxpayer_type"}),
    "business.turnover_band_set": frozenset({"fy", "band"}),
    "business.frequency_set": frozenset({"frequency", "effective_from", "warnings"}),
    "business.channels_update": frozenset({"enabled"}),
    "business.numbering_update": frozenset({"prefixes"}),  # #461: kind -> prefix, first number; no amounts
    "business.marketplace_operator_gstin_set": frozenset({"marketplace"}),  # F1: which marketplace; the GSTIN is in the settings table
    "business.marketplace_default_unit_set": frozenset({"marketplace"}),  # F2: which marketplace; the unit is in the settings table
    "business.numbering_live_on": frozenset({"kinds"}),  # #477: the document kinds that left practice mode
    "business.signature_set": frozenset({"content_type", "bytes"}),  # #601: the picture's type and size; the picture is in business.signatures
    "business.signature_removed": frozenset(),  # #601
    "business.logo_set": frozenset({"content_type", "bytes"}),  # #613: the picture's type and size; the picture is in business.logos
    "business.logo_removed": frozenset(),  # #613
    "business.gstin_locked": frozenset(),
    # Team (LLD-2 §4). member.accept is written by identity.auth_accept_invitation.
    "member.invite": frozenset({"role"}),
    "member.invite_resend": frozenset(),
    "member.invite_cancel": frozenset(),
    "member.accept": frozenset({"role"}),
    "member.role_change": frozenset({"from", "to"}),
    # One row per request under a support grant (LLD-2 §6.2), written by business_uow.
    "support.view": frozenset({"method", "route_template", "object_id", "refused"}),  # refused: not a shared section
    "support.grant": frozenset({"expires_at", "sections", "replaced"}),  # replaced: the grant it ended, if any
    "support.sections_change": frozenset({"sections", "previous_sections"}),
    "support.revoke": frozenset(),
    # The company's own team (D-187), on the acting person's log. No email: which list was opened and how long it was.
    "staff.joined": frozenset({"role"}),
    "staff.emails_viewed": frozenset({"kind", "count", "metric"}),
    "staff.customers_listed": frozenset({"count", "metric"}),
    "staff.invited": frozenset({"role"}),
    "staff.invite_cancelled": frozenset(),
    "staff.role_changed": frozenset({"from", "to"}),
    "staff.removed": frozenset(),
    # Support requests answered by the team (D-188): the target is the request; never the message or the subject.
    "staff.request_replied": frozenset({"message_id"}),
    "staff.request_status_changed": frozenset({"from", "to"}),
    # The audit log's CSV export logs itself with its filters (LLD-2 §7 [D, RM42-11]).
    "audit.export": frozenset({"kind", "actor", "from", "to"}),
    # "Download all your data" (issue #699): who asked and when is the row itself; no figures.
    "business.data_export": frozenset(),
    # Closing a business (issue #699): survey codes and choices, never the comment or the phone number.
    "business.closing_started": frozenset({"reasons", "call_me", "offer_shown", "erase_after"}),
    "business.closing_undone": frozenset(),
    "business.retention_offer_accepted": frozenset({"months"}),
    # Day 30 (issue #699 part 3): rows deleted per table and files deleted; written by the worker in the erase itself.
    "business.erased": frozenset({"rows", "files"}),
    # Reason-required actions (permissions.yaml); their data keys come with their slices.
    **{action: frozenset() for action in REASON_REQUIRED},
    # Catalog (LLD-3 §9): IDs, product codes, changed field names and GST rate values only.
    "product.created": frozenset({"code", "import_run_id", "row_number"}),
    "product.updated": frozenset({"code", "fields", "import_run_id", "row_number"}),
    "product.archived": frozenset({"code"}),
    "product.unarchived": frozenset({"code", "import_run_id", "row_number"}),
    "product.deleted": frozenset({"code"}),
    "product.rate_added": frozenset({"rate_id", "rate", "valid_from", "import_run_id", "row_number"}),
    "product.rate_voided": frozenset({"rate_id", "rate", "valid_from"}),
    "product.rate_confirmed": frozenset({"rate_id", "rate"}),
    "product.rate_unconfirmed": frozenset({"rate_id", "rate"}),
    # No customer name, address or GSTIN in audit data (LLD-3 §9): field names only.
    "customer.created": frozenset(),
    "customer.updated": frozenset({"fields"}),
    "customer.archived": frozenset(),
    "customer.unarchived": frozenset(),
    "customer.deleted": frozenset(),
    # Drafts are not GST records; no buyer or amounts in audit data.
    "draft.created": frozenset(),
    "draft.updated": frozenset(),
    "draft.deleted": frozenset(),
    # Finalize (LLD-4 §12): numbers, kinds and codes only; no amounts, names or GSTINs.
    "document.finalized": frozenset({"number", "kind", "practice", "draft_id", "return_period", "form"}),
    "invoice.cancelled": frozenset({"number", "practice", "reason", "duplicate_of", "stock_reversals"}),
    "credit_note.issued": frozenset({"number", "practice", "original_id", "original_number", "reason", "return_period",
                                     "form"}),
    "debit_note.issued": frozenset({"number", "practice", "original_id", "original_number", "reason", "return_period",
                                     "form"}),
    "document.pdf_requested": frozenset({"attempt"}),
    # Payments received (#599): the invoice number, payment id, mode and date; no amounts, like finalize.
    "payment.recorded": frozenset({"payment_id", "number", "mode", "received_on"}),
    "payment.removed": frozenset({"payment_id", "number"}),  # reason required
    "payments.settings_saved": frozenset({"upi_set"}),
    "payments.bank_account_saved": frozenset(),  # never the account number or the name (#990)
    "payments.bank_account_removed": frozenset(),
    "document.pos_override": frozenset({"computed_pos", "chosen_pos"}),  # reason required (G16)
    # Stock ledger (R2-M3): the product code and the signed quantity only; no cost or price.
    "stock.received": frozenset({"code", "quantity"}),
    "stock.adjusted": frozenset({"code", "quantity"}),
    "stock.opening_set": frozenset({"code", "quantity"}),
    "stock.reversed": frozenset({"code", "quantity"}),
    "catalog.import_applied": frozenset({"counts"}),  # row counts only
    "catalog.import_superseded": frozenset({"superseded_by"}),
    # Uploads (LLD-7 §11): the section and ids only, never a file's contents or name.
    "imports.upload_received": frozenset({"section", "upload_id"}),
    # #935: what the reading being replaced said (a status and a reject code), by which version, and when.
    "imports.upload_try_again": frozenset({"upload_id"}),
    "imports.upload_is_bill": frozenset({"upload_id", "was"}),
    "imports.upload_non_gst": frozenset({"upload_id", "was"}),
    "imports.upload_read_again": frozenset({"upload_id", "was", "reason", "read_version", "read_at", "new_version"}),
    "imports.rejected": frozenset({"section", "upload_id", "reason"}),
    "imports.marketplace_summary_read": frozenset({"marketplace", "dated", "amended_rows"}),  # #910
    "imports.doc_numbers_read": frozenset({"marketplace", "listed", "left_out"}),  # #903: counts only
    # A zip of reports (bundle plan): ids and counts only, never a file name from inside it.
    "imports.bundle_upload": frozenset({"bundle_id"}),
    "imports.bundle_classified": frozenset({"bundle_id", "files", "used", "not_used", "not_selected"}),
    "imports.bundle_staged": frozenset({"bundle_id", "uploads"}),
    "imports.bundle_rejected": frozenset({"bundle_id", "reason"}),
    "imports.run_discarded": frozenset({"run_id", "section"}),
    # A user's decision on a held row; the note is the audit reason. No cell values.
    "imports.row_set_aside": frozenset({"run_id", "row_id", "hold_reason"}),
    "imports.row_accepted": frozenset({"run_id", "row_id", "hold_reason"}),
    "imports.row_fixed": frozenset({"run_id", "row_id", "hold_reason", "field"}),  # the field only, not the value
    # Confirming a run into documents (R1-M7): counts only, never a number, GSTIN or value.
    "imports.confirmed": frozenset({"run_id", "section", "documents", "lines", "accepted_changes", "skipped_changes"}),
    "imports.none_this_month": frozenset({"section", "month"}),
    # Purchase invoices (R2-M2): ids, counts and the reader's id only; never a number, GSTIN, name or value.
    "imports.purchase_file_received": frozenset({"file_id"}),
    "imports.purchase_file_rejected": frozenset({"file_id", "reason"}),
    "imports.purchase_file_read": frozenset({"file_id", "drafts", "reader"}),
    "imports.purchase_file_moved": frozenset({"file_id", "purpose"}),  # #954: to the other section, before confirming
    "imports.purchase_ai_read_skipped": frozenset({"file_id", "reader", "outcome"}),  # #595: a fixed code, no value
    "imports.purchase_confirmed": frozenset({"review_id", "draft_id", "lines", "purpose", "reverse_charge"}),
    "imports.purchase_discarded": frozenset({"review_id", "draft_id"}),
    "imports.purchase_note_added": frozenset({"note_id", "review_id", "kind", "draft_id"}),  # #551, #890: never the number or amounts
    # Own sales invoices read by AI (#732): ids, counts, fixed codes and field names; never a number, GSTIN or value.
    "imports.own_ai_file_received": frozenset({"file_id"}),
    "imports.own_ai_file_rejected": frozenset({"file_id", "reason"}),
    "imports.own_ai_file_read": frozenset({"file_id", "drafts", "reader", "outcome"}),
    "imports.own_ai_read_skipped": frozenset({"file_id", "reader", "outcome"}),
    "imports.own_ai_confirmed": frozenset({"draft_id", "review_id", "run_id", "lines", "differences_accepted",
                                           "fields_changed"}),
    "imports.own_ai_set_aside": frozenset({"draft_id"}),
    # GSTR-2B files (#597): ids, the period and a count only; never a GSTIN, number or amount.
    "imports.gstr2b_file_received": frozenset({"file_id"}),
    "imports.gstr2b_file_rejected": frozenset({"file_id", "reason"}),
    "imports.gstr2b_file_read": frozenset({"file_id", "period", "records"}),
    # Marketplace payout files (#647): ids and counts only; never a sub-order, transaction or amount.
    "imports.payout_file_received": frozenset({"file_id"}),
    "imports.payout_file_rejected": frozenset({"file_id", "reason"}),
    "imports.payout_file_read": frozenset({"file_id", "lines", "held"}),
    # Accepting a warning on a return as shown (R1-M8): the check code and how many items; the note is the reason.
    "filing.accept_warning": frozenset({"check_code", "count"}),
    # A GSTR-1 file made from a return (R1-M8): which snapshot, its version and how many files. Never a figure.
    "filing.exported": frozenset({"snapshot_id", "version", "parts"}),
    "filing.period_files_made": frozenset({"export_id", "kind", "period", "sales_lines", "purchase_lines"}),  # counts only
    # R3 gate: which period and item the business confirmed or took back, and the button being opened. No figures.
    "filing.period_confirmation": frozenset({"kind", "period", "item", "confirmed"}),
    "filing.period_file_opened": frozenset({"kind", "period"}),
    "returns.filed": frozenset({"snapshot_id", "version", "changed_since_export"}),
    # A GSTR-3B or PMT-06 the user filed on the portal outside Kartaa (#424): the form only; the ARN is on the event row.
    "returns.filed_outside": frozenset({"form"}),
    # An IFF submitted on the portal and not filed yet (#489): the date the user gave. Taking it back is reason-required.
    "returns.iff_submitted": frozenset({"submitted_on"}),
    # Table 13 (documents issued) confirmed for a return: its version and row counts. No document numbers.
    "return.table13_confirmed": frozenset({"version", "rows", "counted"}),
    # A GSTR-3B worksheet (R1-M8b): its version, and for entries the save number and the field names that changed. The
    # amounts live in the insert-only worksheet tables, never in an audit row.
    "annual_return.turnover_declared": frozenset({"fy", "seq", "turnover_band"}),
    "annual_return.filed": frozenset({"fy", "seq", "returns_not_counted"}),
    "annual_return.not_required": frozenset({"fy", "seq", "turnover_band", "returns_not_counted"}),
    "annual_return.reopened": frozenset({"fy", "seq"}),
    "annual_return.files_kept": frozenset({"fy"}),
    "annual_return.files_released": frozenset({"fy"}),
    "annual_return.files_deleted": frozenset({"fy", "files"}),
    "worksheet.built": frozenset({"version"}),
    "worksheet.entered": frozenset({"seq", "previous_seq", "fields"}),
}

_INSERT = text(
    "insert into platform.audit_log"
    " (id, business_id, user_id, support_grant_id, action, target_kind, target_id, reason, data, request_id)"
    " values (:id, :business_id, :user_id, :grant, :action, :target_kind, :target_id, :reason,"
    " cast(:data as jsonb), :request_id)"
)


def record(
    uow,
    action: str,
    target_kind: str,
    target_id: uuid.UUID | None = None,
    *,
    reason: str | None = None,
    data: dict | None = None,
    user_level: bool = False,
) -> uuid.UUID:
    """Write one audit row in `uow`'s transaction and return its ID.

    `user_level` rows (sign-in, TOTP) have no business even inside a business request.
    """
    if action not in ALLOWED_DATA:
        raise ValueError(f"audit action {action!r} is not registered")
    extra = set(data or {}) - ALLOWED_DATA[action]
    if extra:
        raise ValueError(f"audit data keys not allowed for {action}: {sorted(extra)}")
    if action in REASON_REQUIRED:
        reason = require_reason(action, reason)
    p = uow.principal
    if p.user_id is None and (user_level or p.business_id is None):
        raise ValueError("a user-level audit row needs a signed-in user")
    row_id = uuid7()
    uow.tx.execute(
        _INSERT,
        {
            "id": row_id,
            "business_id": None if user_level else p.business_id,
            "user_id": p.user_id,
            "grant": None if user_level else p.support_grant_id,
            "action": action,
            "target_kind": target_kind,
            "target_id": target_id,
            "reason": reason,
            "data": json.dumps(data or {}, sort_keys=True),
            "request_id": p.request_id,
        },
    )
    return row_id
