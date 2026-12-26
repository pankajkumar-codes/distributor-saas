"""What other modules may use from filing (LLD-5 §12). S6 groundwork: the supply-line
shape sales produces for a finalized document, and the GSTR-1 section builder."""

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..data_export import export_files, export_tables
from ..build import CaFlag, ReturnBuild, build_return
from ..client_status import ClientStatus, DueReturn, client_status
from ..reminders import run as run_due_reminders
from ..annual_files import run as run_annual_file_cleanup
from ..checks import Finding, run_checks
from ..periods import (
    DocumentRef,
    PeriodLocked,
    ReturnInstance,
    assert_period_open,
    ensure_instances,
    gstr1_period_month,
    instances_between,
    target_return_instance,
)
from ..entitlement import invoicing_allowed, set_invoice_check
from .. import plans
from ..plans import FREE_INVOICES, GST_NOTE, INVOICING, prorated_change
from ..gstr1 import Amounts, BadSupplyLine, Gstr1Sections, SupplyLine, build_sections, reconciliation_gap

def free_for_now() -> bool:
    """True while payments are a placeholder (D-074): nothing is charged and no plan is required."""
    return plans.FREE_FOR_NOW


def has_filed_return(tx: Session) -> bool:
    """The bound business has marked a return filed that Kartaa prepared. One filed outside Kartaa doesn't count."""
    return bool(tx.execute(text(
        "select exists (select 1 from filing.instance_events where kind = 'filed' and snapshot_id is not null"
        " and business_id = nullif(current_setting('app.tenant_id', true), '')::uuid)"
    )).scalar())


__all__ = [
    "has_filed_return",
    "export_files",
    "export_tables",
    "ClientStatus",
    "DueReturn",
    "client_status",
    "run_due_reminders",
    "run_annual_file_cleanup",
    "FREE_INVOICES",
    "GST_NOTE",
    "INVOICING",
    "free_for_now",
    "invoicing_allowed",
    "plans",
    "set_invoice_check",
    "prorated_change",
    "Amounts",
    "BadSupplyLine",
    "CaFlag",
    "DocumentRef",
    "Finding",
    "Gstr1Sections",
    "PeriodLocked",
    "ReturnBuild",
    "ReturnInstance",
    "SupplyLine",
    "assert_period_open",
    "build_return",
    "build_sections",
    "ensure_instances",
    "gstr1_period_month",
    "instances_between",
    "reconciliation_gap",
    "run_checks",
    "target_return_instance",
]
