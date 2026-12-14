"""The pieces each module hands to "Download all your data" (issue #699, docs/ACCOUNT_CLOSURE.md).

A module's interface offers `export_tables(tx)` and, where it keeps files, `export_files(...)`. Both
read under the caller's tenant transaction, so row-level security limits every row to the
business being exported; nothing here takes a business ID from a client.

    def export_tables(tx) -> list[Table]:
        return [dump(tx, "catalog.products", order_by="created_at, id"), ...]

`dump` writes every column of one of the module's own tables, in table order, so a column
added later is exported without a code change. A module leaves out a column only when it
holds a secret or a hash (`omit`). Cells are written by `csv_export.to_csv`, which makes
formula-like text safe and refuses floats; JSON columns are written as JSON text.
"""

import json
import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text

from .csv_export import to_csv

_TABLE = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
_ORDER = re.compile(r"^[a-z0-9_, ]+$")


@dataclass(frozen=True)
class Table:
    """One CSV file in the ZIP: `<folder>/<name>.csv`."""

    folder: str
    name: str
    header: tuple[str, ...]
    rows: list[tuple]

    @property
    def path(self) -> str:
        return f"{self.folder}/{self.name}.csv"

    def csv(self) -> bytes:
        # utf-8-sig so Excel opens Indian names and the rupee sign correctly
        return to_csv(self.header, self.rows).encode("utf-8-sig")


@dataclass(frozen=True)
class File:
    """One stored object copied into the ZIP at `path`. `key` is a storage key of this business."""

    path: str
    key: str


def _cell(value: Any) -> Any:
    if isinstance(value, dict | list):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    if isinstance(value, memoryview | bytes):
        return None  # never binary in a CSV; no exported table has such a column today
    return value


def dump(tx, table: str, *, folder: str, order_by: str, omit: frozenset[str] = frozenset()) -> Table:
    """Every row of `table` that row-level security lets this transaction see, all columns but `omit`."""
    if not _TABLE.match(table) or not _ORDER.match(order_by):
        raise ValueError(f"bad table or order {table!r} {order_by!r}")
    result = tx.execute(text(f"select * from {table} order by {order_by}"))  # noqa: S608 (names checked above)
    keys = [k for k in result.keys() if k not in omit]
    rows = [tuple(_cell(m[k]) for k in keys) for m in result.mappings()]
    return Table(folder, table.split(".", 1)[1], tuple(keys), rows)


_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_name(name: str, fallback: str) -> str:
    """A file name for inside the ZIP: letters, digits, dot, dash and underscore; never a path."""
    cleaned = _UNSAFE.sub("-", name).strip("-.")[:120]
    return cleaned or fallback
