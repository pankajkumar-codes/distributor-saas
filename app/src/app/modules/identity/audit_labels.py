"""What the audit-log screen shows for each action and target (LLD-2 §7 [D, RM42-12]).

One table for every action any module records: its label and its kind, which is the
screen's filter group (Invoices, GST Filing, Team & settings, Support). A test fails on
an action registered with `platform_common.audit` that has no label here. Targets map to
the screen that shows them, and that screen's permission, for the row's link.
"""

from platform_common.permissions import Permission

KINDS = ("invoices", "gst_filing", "team_settings", "support")

# action -> (label, kind)
ACTIONS: dict[str, tuple[str, str]] = {
    "auth.signup": ("Signed up", "team_settings"),
    "auth.signin": ("Signed in", "team_settings"),
    "auth.password_reset": ("Reset their password", "team_settings"),
    "auth.password_change": ("Changed their password", "team_settings"),
    "auth.totp_on": ("Turned on two-step sign-in", "team_settings"),
    "auth.totp_off": ("Turned off two-step sign-in", "team_settings"),
    "auth.totp_nudge_dismissed": ("Chose not to turn on two-step sign-in for now", "team_settings"),
    "auth.due_reminders_on": ("Turned on GST due-date reminder emails", "team_settings"),
    "auth.due_reminders_off": ("Turned off GST due-date reminder emails", "team_settings"),
    "auth.totp_removed_by_support": ("Support turned off two-step sign-in", "support"),
    "auth.signout_all": ("Signed out everywhere", "team_settings"),
    "auth.session_replaced": ("Signed in here and ended the other session", "team_settings"),
    "auth.signin_declined": ("Kept the other session and did not sign in", "team_settings"),
    "business.create": ("Created the business", "team_settings"),
    "business.profile_update": ("Changed the business details", "team_settings"),
    "business.turnover_band_set": ("Set the turnover band", "team_settings"),
    "business.frequency_set": ("Set the GST filing frequency", "gst_filing"),
    "business.channels_update": ("Changed the marketplaces", "team_settings"),
    "business.numbering_update": ("Changed the invoice numbering", "invoices"),
    "business.marketplace_operator_gstin_set": ("Set the marketplace's GSTIN for the state", "team_settings"),
    "business.marketplace_default_unit_set": ("Chose the marketplace default unit", "team_settings"),
    "business.numbering_live_on": ("Turned on live invoice numbering", "invoices"),
    "business.signature_set": ("Saved the invoice signature", "invoices"),
    "business.signature_removed": ("Removed the invoice signature", "invoices"),
    "business.logo_set": ("Saved the invoice logo", "invoices"),
    "business.logo_removed": ("Removed the invoice logo", "invoices"),
    "business.gstin_locked": ("GSTIN locked after the first invoice", "team_settings"),
    "member.invite": ("Invited a member", "team_settings"),
    "member.invite_resend": ("Resent an invite", "team_settings"),
    "member.invite_cancel": ("Cancelled an invite", "team_settings"),
    "member.accept": ("Joined the business", "team_settings"),
    "member.role_change": ("Changed a member's role", "team_settings"),
    "members.deactivate": ("Deactivated a member", "team_settings"),
    "members.reactivate": ("Reactivated a member", "team_settings"),
    "returns.filed": ("Marked a return filed", "gst_filing"),
    "returns.filed_outside": ("Marked a return filed outside Kartaa", "gst_filing"),
    "returns.unlock": ("Unlocked a filed period", "gst_filing"),
    "returns.iff_submitted": ("Marked an IFF submitted on the portal", "gst_filing"),
    "returns.iff_submission_cleared": ("Took back an IFF's submitted mark", "gst_filing"),
    "return.table13_confirmed": ("Confirmed the documents issued for a return", "gst_filing"),
    "documents.s34_override": ("Overrode the credit-note time limit", "invoices"),
    "filing.accept_warning": ("Accepted a filing warning", "gst_filing"),
    "filing.exported": ("Prepared a GSTR-1 file", "gst_filing"),
    "filing.period_files_made": ("Prepared a sales and purchases file for a period", "gst_filing"),
    "filing.period_confirmation": ("Confirmed, or took back, a filing check for a period", "gst_filing"),
    "filing.period_file_opened": ("Opened the file for a period", "gst_filing"),
    "annual_return.turnover_declared": ("Answered the annual return turnover question", "gst_filing"),
    "annual_return.filed": ("Marked the annual return filed", "gst_filing"),
    "annual_return.not_required": ("Recorded that the annual return is not required", "gst_filing"),
    "annual_return.reopened": ("Reopened the annual return", "gst_filing"),
    "worksheet.built": ("Prepared a GSTR-3B worksheet", "gst_filing"),
    "worksheet.entered": ("Entered figures on a GSTR-3B worksheet", "gst_filing"),
    "imports.changed_line_choice": ("Chose how to treat a changed line", "gst_filing"),
    "support.view": ("Support viewed the business", "support"),
    "support.grant": ("Gave support access", "support"),
    "support.revoke": ("Ended support access", "support"),
    "audit.export": ("Exported the audit log", "team_settings"),
    "business.data_export": ("Downloaded all the business's data", "team_settings"),
    # Catalog (LLD-3 §9). Products sit with invoices: the filter groups are the four
    # LLD-2 §7 names, and products are what invoices are made of.
    "product.created": ("Added a product", "invoices"),
    "product.updated": ("Edited a product", "invoices"),
    "product.archived": ("Archived a product", "invoices"),
    "product.unarchived": ("Restored a product", "invoices"),
    "product.deleted": ("Deleted a product", "invoices"),
    "product.rate_added": ("Added a GST rate", "invoices"),
    "product.rate_voided": ("Voided a GST rate", "invoices"),
    "product.rate_confirmed": ("Marked a GST rate confirmed with CA", "invoices"),
    "product.rate_unconfirmed": ("Removed a GST rate's CA confirmation", "invoices"),
    "customer.created": ("Added a customer", "invoices"),
    "customer.updated": ("Edited a customer", "invoices"),
    "customer.archived": ("Archived a customer", "invoices"),
    "customer.unarchived": ("Restored a customer", "invoices"),
    "customer.deleted": ("Deleted a customer", "invoices"),
    "draft.created": ("Started an invoice draft", "invoices"),
    "draft.updated": ("Edited an invoice draft", "invoices"),
    "draft.deleted": ("Deleted an invoice draft", "invoices"),
    "document.finalized": ("Finalized an invoice", "invoices"),
    "credit_note.issued": ("Issued a credit note", "invoices"),
    "debit_note.issued": ("Issued a debit note", "invoices"),
    "invoice.cancelled": ("Cancelled an invoice", "invoices"),
    "document.pos_override": ("Changed an invoice's place of supply", "invoices"),
    "document.pdf_requested": ("Asked for an invoice PDF", "invoices"),
    "payment.recorded": ("Recorded a payment received", "invoices"),
    "payment.removed": ("Removed a payment", "invoices"),
    "payments.settings_saved": ("Changed the UPI details for invoices", "team_settings"),
    "stock.received": ("Received stock from a purchase invoice", "invoices"),
    "stock.adjusted": ("Corrected a stock count", "invoices"),
    "stock.reversed": ("Reversed a stock movement", "invoices"),
    "catalog.import_applied": ("Imported products from a file", "invoices"),
    "catalog.import_superseded": ("Replaced a product file preview with a new upload", "invoices"),
    "imports.upload_received": ("Uploaded a file", "gst_filing"),
    "imports.bundle_upload": ("Uploaded a zip of reports", "gst_filing"),
    "imports.bundle_classified": ("Sorted a zip of reports", "gst_filing"),
    "imports.bundle_staged": ("Started reading the files of a zip", "gst_filing"),
    "imports.bundle_rejected": ("A zip of reports could not be read", "gst_filing"),
    "imports.rejected": ("A file could not be read", "gst_filing"),
    "imports.purchase_file_received": ("Uploaded a purchase invoice", "gst_filing"),
    "imports.purchase_file_rejected": ("A purchase invoice could not be read", "gst_filing"),
    "imports.purchase_file_read": ("Read a purchase invoice", "gst_filing"),
    "imports.purchase_ai_read_skipped": ("AI could not read a purchase bill; it was typed in", "gst_filing"),
    "imports.gstr2b_file_received": ("Uploaded a GSTR-2B", "gst_filing"),
    "imports.gstr2b_file_rejected": ("A GSTR-2B could not be read", "gst_filing"),
    "imports.gstr2b_file_read": ("Read a GSTR-2B", "gst_filing"),
    "imports.payout_file_received": ("Uploaded a marketplace payments file", "gst_filing"),
    "imports.payout_file_rejected": ("A marketplace payments file could not be read", "gst_filing"),
    "imports.payout_file_read": ("Read a marketplace payments file", "gst_filing"),
    "imports.purchase_confirmed": ("Confirmed a purchase invoice", "gst_filing"),
    "imports.purchase_discarded": ("Discarded a purchase invoice", "gst_filing"),
    "imports.run_discarded": ("Discarded an uploaded file's preview", "gst_filing"),
    "imports.row_set_aside": ("Set aside a row from an uploaded file", "gst_filing"),
    "imports.row_accepted": ("Accepted a row from an uploaded file as it stands", "gst_filing"),
    "imports.row_fixed": ("Filled in a missing value on a row from an uploaded file", "gst_filing"),
    # Rows copied from identity.audit_events (LLD-1 §3.6) keep their stock-era names.
    "tenant.created": ("Created the business", "team_settings"),
    "member.added": ("Added a member", "team_settings"),
    "member.deactivated": ("Deactivated a member", "team_settings"),
    "member.reactivated": ("Reactivated a member", "team_settings"),
    "invitation.created": ("Invited a member", "team_settings"),
    "invitation.resent": ("Resent an invite", "team_settings"),
    "invitation.revoked": ("Cancelled an invite", "team_settings"),
    "invitation.accepted": ("Joined the business", "team_settings"),
}


def actions_of_kind(kind: str) -> list[str]:
    return sorted(action for action, (_, k) in ACTIONS.items() if k == kind)


def label(action: str) -> str:
    """An action without a label still shows, by its name, rather than vanishing."""
    return ACTIONS.get(action, (action, ""))[0]


# target kind -> (SPA route under /b/{b}, permission needed to open it)
TARGETS: dict[str, tuple[str, Permission]] = {
    "document": ("/invoices/{id}", Permission.CATALOG_VIEW),
    "draft": ("/invoices/drafts/{id}", Permission.DOCUMENTS_VIEW),
    "product": ("/products/{id}", Permission.CATALOG_VIEW),
    "customer": ("/customers/{id}", Permission.CATALOG_VIEW),
    "product_import": ("/products/imports/{id}", Permission.CATALOG_VIEW),
    "return_instance": ("/filing/{id}", Permission.RETURNS_PREPARE),
    "member": ("/settings/team", Permission.MEMBERS_MANAGE),
    "membership": ("/settings/team", Permission.MEMBERS_MANAGE),
    "invitation": ("/settings/team", Permission.MEMBERS_MANAGE),
    "business": ("/settings/company", Permission.SETTINGS_EDIT),
    "tenant": ("/settings/company", Permission.SETTINGS_EDIT),
    "support_grant": ("/settings/support", Permission.AUDIT_VIEW),
}
