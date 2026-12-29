"""What imports offers the rest of the app (LLD-3 §7.1: read_table, exposed in R1a for
catalog's product CSV; R3-M4: which marketplace files a period lacks, for the filing gate). The file readers are pure
functions over bytes; `missing_platform_months` reads the bound business's uploads, read-only.
"""

from datetime import date

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..data_export import export_files, export_tables
from ..parsing.files import FileRejected, SourceTable, read_table
from ..parsing.normalize import _looks_like_formula
from ..parsing.profiles import FieldKind
from ..gstr2b_itc import itc_from_2b
from ..line_units import units_for_lines
from ..summaries import Summary
from ..summaries import operator_gstin as summary_operator_gstin
from ..summaries import unit as summary_unit
from ..summaries import period_name
from ..summaries import saved as marketplace_summaries
from .platform_files import ReportGap, missing_platform_months, platform_report_gaps

__all__ = [
    "FileRejected",
    "SourceTable",
    "export_files",
    "export_tables",
    "itc_from_2b",
    "looks_like_formula",
    "mark_raw_files_deleted",
    "mark_raw_files_missing",
    "ReportGap",
    "Summary",
    "marketplace_summaries",
    "missing_platform_months",
    "period_name",
    "platform_report_gaps",
    "read_table",
    "summary_operator_gstin",
    "summary_unit",
    "units_for_lines",
]


def looks_like_formula(value: str) -> bool:
    """A text cell a spreadsheet would run as a formula (=, @, + or - first, after folding
    look-alikes and hidden characters). Callers refuse it; nothing evaluates it."""
    return _looks_like_formula(value, FieldKind.text)


def mark_raw_files_deleted(tx: Session, keys: list[str]) -> int:
    """The bound business's uploads whose raw file was just deleted from storage: set `raw_deleted_at`, so the page
    stops offering the file (issue #706). The rows, runs and everything read from the file stay. Returns how many."""
    if not keys:
        return 0
    return tx.execute(
        text("update imports.uploads set raw_deleted_at = now(), updated_at = now()"
             " where business_id = nullif(current_setting('app.tenant_id', true), '')::uuid"
             " and s3_key = any(:keys) and raw_deleted_at is null"),
        {"keys": keys},
    ).rowcount


def mark_raw_files_missing(tx: Session, start: date, end: date, stored_keys: list[str]) -> int:
    """The bound business's uploads made between two India dates whose raw file is no longer in storage
    (`stored_keys` is everything the business still has there): set `raw_deleted_at`. A repair for a delete that
    went through in storage but was never recorded (issue #706). Returns how many."""
    return tx.execute(
        text("update imports.uploads set raw_deleted_at = now(), updated_at = now()"
             " where business_id = nullif(current_setting('app.tenant_id', true), '')::uuid"
             " and raw_deleted_at is null and not (s3_key = any(:keys))"
             " and (created_at at time zone 'Asia/Kolkata')::date between :start and :end"),
        {"keys": stored_keys, "start": start, "end": end},
    ).rowcount
