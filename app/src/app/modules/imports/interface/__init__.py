"""What imports offers the rest of the app (LLD-3 §7.1: read_table, exposed in R1a for
catalog's product CSV; R3-M4: which marketplace files a period lacks, for the filing gate). The file readers are pure
functions over bytes; `missing_platform_months` reads the bound business's uploads, read-only.
"""

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..data_export import export_files, export_tables
from ..parsing.files import FileRejected, SourceTable, read_table
from ..parsing.normalize import _looks_like_formula
from ..parsing.profiles import FieldKind
from ..line_units import units_for_lines
from .platform_files import missing_platform_months

__all__ = [
    "FileRejected",
    "SourceTable",
    "export_files",
    "export_tables",
    "looks_like_formula",
    "mark_raw_files_deleted",
    "missing_platform_months",
    "read_table",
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
